"""
cot.py — CFTC Commitments of Traders ingestion and parsing.

Downloads the legacy COT ZIP, filters CBOT Wheat (code 001602),
computes 52-week rolling z-scores, and upserts to DuckDB.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

import duckdb

CFTC_ZIP_URL       = "https://www.cftc.gov/dea/newcot/deacot.zip"
WHEAT_CONTRACT_CODE = "001602"
ZSCORE_LOOKBACK    = 52   # weeks


# ── Download & parse ──────────────────────────────────────────────────────────

def _download_cot_zip(url: str = CFTC_ZIP_URL) -> pd.DataFrame:
    logger.bind(module="cot").info(f"Downloading COT ZIP from {url}")
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        name = next((n for n in zf.namelist()
                     if n.lower().endswith((".txt", ".csv"))), None)
        if not name:
            raise ValueError(f"No CSV/TXT in COT ZIP: {zf.namelist()}")
        with zf.open(name) as f:
            df = pd.read_csv(f, low_memory=False)
    logger.bind(module="cot").info(f"Parsed: {len(df)} rows, {len(df.columns)} cols")
    return df


def _parse_wheat_cot(raw: pd.DataFrame) -> pd.DataFrame:
    raw.columns = [c.strip().lower().replace(" ", "_") for c in raw.columns]

    # Find contract-code column
    code_col = next((c for c in raw.columns
                     if "code" in c and "contract" in c), None)
    if code_col is None:
        raise ValueError(f"Cannot find contract code column. Cols: {raw.columns[:10].tolist()}")

    wheat = raw[raw[code_col].astype(str).str.strip() == WHEAT_CONTRACT_CODE].copy()
    if wheat.empty:
        raise ValueError(f"Wheat code {WHEAT_CONTRACT_CODE} not found.")

    # Date column
    date_col = next((c for c in wheat.columns if "date" in c), None)
    if date_col is None:
        raise ValueError("Cannot find date column in COT data.")

    def _find(candidates: list[str]) -> str | None:
        return next((c for c in candidates if c in wheat.columns), None)

    comm_long  = _find(["comm_positions_long_all","commercial_long_all","comm_long_all"])
    comm_short = _find(["comm_positions_short_all","commercial_short_all","comm_short_all"])
    nc_long    = _find(["noncomm_positions_long_all","noncommercial_long_all","noncomm_long_all"])
    nc_short   = _find(["noncomm_positions_short_all","noncommercial_short_all","noncomm_short_all"])
    oi_col     = _find(["open_interest_all","open_interest_(all)","open_interest"])

    result = pd.DataFrame()
    result["report_date"]    = pd.to_datetime(wheat[date_col].astype(str), errors="coerce")
    result["commercial_long"]  = pd.to_numeric(wheat[comm_long],  errors="coerce") if comm_long  else 0
    result["commercial_short"] = pd.to_numeric(wheat[comm_short], errors="coerce") if comm_short else 0
    result["noncomm_long"]     = pd.to_numeric(wheat[nc_long],    errors="coerce") if nc_long    else 0
    result["noncomm_short"]    = pd.to_numeric(wheat[nc_short],   errors="coerce") if nc_short   else 0
    result["open_interest"]    = pd.to_numeric(wheat[oi_col],     errors="coerce") if oi_col     else 0

    result = result.dropna(subset=["report_date"]).sort_values("report_date").reset_index(drop=True)
    result["commercial_net"] = result["commercial_long"]  - result["commercial_short"]
    result["spec_net"]       = result["noncomm_long"]     - result["noncomm_short"]
    result["oi_pct_change"]  = result["open_interest"].pct_change()
    return result


def _add_zscores(df: pd.DataFrame, lookback: int = ZSCORE_LOOKBACK) -> pd.DataFrame:
    min_p = max(4, lookback // 4)
    for col in ["commercial_net", "spec_net"]:
        m = df[col].rolling(lookback, min_periods=min_p).mean()
        s = df[col].rolling(lookback, min_periods=min_p).std()
        df[f"{col}_zscore"] = (df[col] - m) / s.replace(0, np.nan)
    df["extreme_spec_long"]  = df["spec_net_zscore"] > 2.0
    df["commercial_bullish"] = df["commercial_net_zscore"] > 1.5
    return df


# ── Public API ────────────────────────────────────────────────────────────────

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=5, max=60))
def build_cot_history(start: datetime, end: datetime) -> pd.DataFrame:
    """Download full COT ZIP and return wheat history with z-scores."""
    raw   = _download_cot_zip()
    wheat = _parse_wheat_cot(raw)
    wheat = _add_zscores(wheat)
    mask  = (wheat["report_date"] >= pd.Timestamp(start)) & \
            (wheat["report_date"] <= pd.Timestamp(end))
    result = wheat[mask].copy()
    logger.bind(module="cot").info(
        f"COT history: {len(result)} weeks, {start.date()} → {end.date()}")
    return result


def fetch_cot_report(date: datetime | None = None) -> dict:
    end   = date or datetime.today()
    start = end - timedelta(weeks=60)
    df    = build_cot_history(start, end)
    if df.empty:
        raise ValueError(f"No COT data near {date}")
    if date is not None:
        df = df[df["report_date"] <= pd.Timestamp(date)]
    row = df.iloc[-1]
    return {
        "report_date":           row["report_date"].date(),
        "commercial_net":        int(row["commercial_net"]),
        "spec_net":              int(row["spec_net"]),
        "open_interest":         int(row["open_interest"]),
        "commercial_net_zscore": float(row["commercial_net_zscore"]) if pd.notna(row["commercial_net_zscore"]) else None,
        "spec_net_zscore":       float(row["spec_net_zscore"])       if pd.notna(row["spec_net_zscore"])       else None,
        "oi_pct_change":         float(row["oi_pct_change"])         if pd.notna(row["oi_pct_change"])         else None,
    }


def upsert_cot(conn: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    stg = df[["report_date","commercial_net","spec_net","open_interest",
              "commercial_net_zscore","spec_net_zscore","oi_pct_change",
              "extreme_spec_long","commercial_bullish"]].copy()
    stg["report_date"] = pd.to_datetime(stg["report_date"]).dt.date
    conn.register("_cot_stg", stg)
    conn.execute("""
        INSERT OR REPLACE INTO cot_weekly
        SELECT report_date,commercial_net,spec_net,open_interest,
               commercial_net_zscore,spec_net_zscore,oi_pct_change,
               extreme_spec_long,commercial_bullish,
               current_timestamp,'cftc'
        FROM _cot_stg
    """)
    conn.unregister("_cot_stg")
    return len(stg)


def ingest_cot(conn: duckdb.DuckDBPyConnection) -> int:
    df   = build_cot_history(datetime(2018, 1, 1), datetime.today())
    rows = upsert_cot(conn, df)
    logger.bind(module="cot").info(f"Upserted {rows} rows")
    return rows
