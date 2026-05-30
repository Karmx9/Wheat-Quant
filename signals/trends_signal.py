"""
signals/trends_signal.py — Google Trends demand stress signal.

Signal range: [-1, +1]
  +1  = high demand stress in importing nations (bullish wheat)
  -1  = low search interest (bearish)
   0  = neutral / insufficient data

Logic:
  1. Base signal = tanh(importer_stress_index / 1.5)
  2. Breadth filter: discount 40 % if fewer than 3 countries show elevated z > 1.0
  3. Exporter amplifier: add 0.3 × tanh(exporter_concern / 1.5) (additive, capped)
  4. Lag: 3-day publication lag already applied by trends ingestion layer
"""
from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

import duckdb

TANH_SCALE           = 1.5
BREADTH_THRESHOLD    = 1.0   # z-score above which a country is "elevated"
MIN_ELEVATED_COUNTRIES = 3   # below this, apply breadth discount
BREADTH_DISCOUNT     = 0.40  # fraction to reduce signal by if breadth is low
EXPORTER_WEIGHT      = 0.30  # additive weight on exporter concern

# Country score columns in trends_weekly (must match schema in feature_store.py)
COUNTRY_SCORE_COLS = {
    "egypt_score":       0.30,
    "turkey_score":      0.25,
    "indonesia_score":   0.20,
    "nigeria_score":     0.15,
    "philippines_score": 0.10,
}


def _load_trends(conn: duckdb.DuckDBPyConnection, as_of: date) -> Optional[pd.Series]:
    """Return latest trends row up to (not including) as_of."""
    cutoff = as_of - timedelta(days=1)
    start  = as_of - timedelta(weeks=4)
    df = conn.execute("""
        SELECT date, importer_stress_index, exporter_concern_index,
               egypt_score, turkey_score, indonesia_score,
               nigeria_score, philippines_score
        FROM trends_weekly
        WHERE date <= ? AND date >= ?
        ORDER BY date DESC LIMIT 1
    """, [cutoff, start]).df()
    if df.empty:
        return None
    return df.iloc[0]


def _count_elevated_countries(row: pd.Series) -> int:
    """Count countries with z-score above the breadth threshold."""
    elevated = 0
    for col in COUNTRY_SCORE_COLS:
        val = row.get(col)
        if pd.notna(val) and float(val) > BREADTH_THRESHOLD:
            elevated += 1
    return elevated


def compute_trends_signal(as_of_date: datetime,
                          conn: duckdb.DuckDBPyConnection) -> tuple[float, dict]:
    """
    Compute the Google Trends demand signal for as_of_date.

    Returns:
        (signal_value, metadata_dict)
    """
    as_of = as_of_date.date() if isinstance(as_of_date, datetime) else as_of_date

    row = _load_trends(conn, as_of)
    if row is None:
        logger.bind(module="trends_signal", date=str(as_of)).warning("No trends data → neutral")
        return 0.0, {"signal": 0.0, "reason": "no_data", "as_of_date": str(as_of)}

    importer_stress   = row.get("importer_stress_index")
    exporter_concern  = row.get("exporter_concern_index")

    if pd.isna(importer_stress):
        return 0.0, {"signal": 0.0, "reason": "null_importer_index", "as_of_date": str(as_of)}

    importer_stress  = float(importer_stress)
    exporter_concern = float(exporter_concern) if pd.notna(exporter_concern) else 0.0

    # Base signal from importer stress
    base_signal = float(np.tanh(importer_stress / TANH_SCALE))

    # Breadth filter
    n_elevated = _count_elevated_countries(row)
    breadth_ok = n_elevated >= MIN_ELEVATED_COUNTRIES
    if not breadth_ok:
        base_signal *= (1.0 - BREADTH_DISCOUNT)

    # Exporter amplifier (additive)
    exporter_contrib = EXPORTER_WEIGHT * float(np.tanh(exporter_concern / TANH_SCALE))
    combined = base_signal + exporter_contrib

    final = float(np.clip(combined, -1.0, 1.0))

    logger.bind(module="trends_signal", date=str(as_of)).info(
        f"Trends signal={final:.3f}, importer_z={importer_stress:.3f}, "
        f"elevated_countries={n_elevated}/{len(COUNTRY_SCORE_COLS)}")

    return final, {
        "signal":                 final,
        "base_signal":            base_signal,
        "importer_stress_index":  importer_stress,
        "exporter_concern_index": exporter_concern,
        "exporter_contrib":       exporter_contrib,
        "elevated_countries":     n_elevated,
        "breadth_ok":             breadth_ok,
        "as_of_date":             str(as_of),
    }
