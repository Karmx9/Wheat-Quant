"""
trends.py — Google Trends demand signal via pytrends.

Monitors wheat-related search stress in top wheat-importing nations.
Applies 10 s + jitter rate limiting and 6-day local cache.
"""
from __future__ import annotations

import json
import random
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_random_exponential

import duckdb

CACHE_DIR       = Path("data/raw/trends")
CACHE_MAX_AGE_D = 6

IMPORTER_KEYWORDS = ["wheat price", "flour price", "bread price", "wheat import"]
EXPORTER_KEYWORDS = ["wheat drought", "crop failure", "wheat shortage"]

IMPORTER_CONFIGS = {
    "EG": {"name": "Egypt",       "weight": 0.30},
    "TR": {"name": "Turkey",      "weight": 0.25},
    "ID": {"name": "Indonesia",   "weight": 0.20},
    "NG": {"name": "Nigeria",     "weight": 0.15},
    "PH": {"name": "Philippines", "weight": 0.10},
}


def _cache_path(country: str, keyword: str, date: datetime) -> Path:
    week = date.strftime("%Y-W%U")
    p    = CACHE_DIR / country / f"{keyword.replace(' ', '_')}_{week}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _fresh(path: Path) -> bool:
    return path.exists() and (time.time() - path.stat().st_mtime) < CACHE_MAX_AGE_D * 86400


@retry(stop=stop_after_attempt(5),
       wait=wait_random_exponential(multiplier=2, min=10, max=120),
       reraise=True)
def _fetch_single(keyword: str, country: str) -> pd.DataFrame:
    from pytrends.request import TrendReq
    pt = TrendReq(hl="en-US", tz=0, timeout=(10, 25))
    pt.build_payload([keyword], cat=0, timeframe="today 3-m", geo=country)
    return pt.interest_over_time()


def fetch_country_trend(country: str, keywords: list[str],
                        date: datetime, use_cache: bool = True) -> dict[str, float]:
    scores: dict[str, float] = {}
    for kw in keywords:
        cp = _cache_path(country, kw, date)
        if use_cache and _fresh(cp):
            cached = json.loads(cp.read_text())
            scores[kw] = cached.get("score", 0.0)
            continue
        try:
            df    = _fetch_single(kw, country)
            score = float(df[kw].iloc[-1]) if (not df.empty and kw in df.columns) else 0.0
            scores[kw] = score
            cp.write_text(json.dumps({"score": score}))
            time.sleep(10 + random.uniform(0, 5))
        except Exception as exc:
            logger.bind(module="trends", country=country, kw=kw).warning(f"Failed: {exc}")
            scores[kw] = 0.0
    return scores


def _zscore(score: float, country: str, keyword: str) -> float:
    history = []
    base    = CACHE_DIR / country
    key     = keyword.replace(" ", "_")
    if base.exists():
        for f in base.glob(f"{key}_*.json"):
            try:
                history.append(json.loads(f.read_text()).get("score", 0.0))
            except Exception:
                pass
    if len(history) < 8:
        return score / 100.0
    arr = np.array(history[-104:])
    std = np.std(arr)
    return float((score - np.mean(arr)) / std) if std > 0 else 0.0


def fetch_trends_signal(date: datetime) -> dict:
    """Compute composite importer stress index (with 3-day pub lag)."""
    eff_date     = date - timedelta(days=3)
    weighted_sum = 0.0
    total_weight = 0.0
    country_scores: dict[str, float] = {}

    for code, cfg in IMPORTER_CONFIGS.items():
        raw    = fetch_country_trend(code, IMPORTER_KEYWORDS, eff_date)
        avg    = np.mean(list(raw.values())) if raw else 0.0
        z      = _zscore(avg, code, "importer_composite")
        country_scores[code] = z
        weighted_sum  += z * cfg["weight"]
        total_weight  += cfg["weight"]

    importer_stress = weighted_sum / total_weight if total_weight else 0.0

    us_raw          = fetch_country_trend("US", EXPORTER_KEYWORDS, eff_date)
    us_avg          = np.mean(list(us_raw.values())) if us_raw else 0.0
    exporter_concern = _zscore(us_avg, "US", "exporter_composite")

    logger.bind(module="trends").info(
        f"Trends: importer={importer_stress:.3f}, exporter={exporter_concern:.3f}")
    return {
        "importer_stress_index":  float(importer_stress),
        "exporter_concern_index": float(exporter_concern),
        "country_scores":         country_scores,
        "date":                   date.date(),
    }


def upsert_trends(conn: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    required = ["date","importer_stress_index","exporter_concern_index",
                "egypt_score","turkey_score","indonesia_score",
                "nigeria_score","philippines_score"]
    for col in required:
        if col not in df.columns:
            df[col] = None
    stg = df[required].copy()
    conn.register("_trends_stg", stg)
    conn.execute("""
        INSERT OR REPLACE INTO trends_weekly
        SELECT date,importer_stress_index,exporter_concern_index,
               egypt_score,turkey_score,indonesia_score,
               nigeria_score,philippines_score,
               current_timestamp,'google_trends'
        FROM _trends_stg
    """)
    conn.unregister("_trends_stg")
    return len(stg)
