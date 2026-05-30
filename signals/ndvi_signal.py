"""
signals/ndvi_signal.py — NDVI crop-health deterioration signal.

Signal range: [-1, +1]
  +1  = severe crop stress across major regions (max bullish wheat)
  -1  = exceptional crop health (max bearish wheat)
   0  = neutral / insufficient data

Logic:
  1. Load 4-week rolling NDVI change per region (up to as_of_date)
  2. Weight by region importance × seasonal multiplier (2× in critical months)
  3. Apply cloud-cover discount when cloud > 60 %
  4. Normalise via historical z-score → tanh squash
  5. Invert sign (declining NDVI → positive signal)
  6. Require ≥ 2 regions with valid data; else return 0.0
"""
from __future__ import annotations

from datetime import datetime, date, timedelta

import numpy as np
import pandas as pd
from loguru import logger

import duckdb

CLOUD_DISCOUNT_THRESHOLD = 60.0   # pct; above this, discount confidence
MIN_VALID_REGIONS        = 2
NORM_WINDOW_WEEKS        = 156    # ~3 years for z-score baseline


def _load_region_ndvi(conn: duckdb.DuckDBPyConnection, region: str,
                      as_of: date, lookback_weeks: int = 12) -> pd.DataFrame:
    """Load NDVI rows strictly before as_of (no lookahead)."""
    cutoff = as_of - timedelta(weeks=1)   # use last completed composite
    start  = as_of - timedelta(weeks=lookback_weeks + 2)
    return conn.execute("""
        SELECT date, mean_ndvi, median_ndvi, pct_stressed,
               cloud_cover_pct, rolling_4wk_change, yoy_ndvi_change
        FROM ndvi_weekly
        WHERE region = ? AND date <= ? AND date >= ?
        ORDER BY date ASC
    """, [region, cutoff, start]).df()


def compute_ndvi_signal(as_of_date: datetime,
                        conn: duckdb.DuckDBPyConnection,
                        regions_config: dict | None = None) -> tuple[float, dict]:
    """
    Compute the NDVI signal for as_of_date.

    Returns:
        (signal_value, metadata_dict)
    """
    if regions_config is None:
        import yaml
        with open("config/regions.yaml") as f:
            regions_config = yaml.safe_load(f)["regions"]

    as_of        = as_of_date.date() if isinstance(as_of_date, datetime) else as_of_date
    month        = as_of.month
    weighted_sum = 0.0
    total_weight = 0.0
    valid_regions = 0
    per_region: dict = {}

    for region_name, cfg in regions_config.items():
        base_weight    = cfg.get("weight", 0.25)
        crit_months    = cfg.get("critical_months", [])
        season_mult    = 2.0 if month in crit_months else 1.0
        eff_weight     = base_weight * season_mult

        df = _load_region_ndvi(conn, region_name, as_of)
        if df.empty or df["mean_ndvi"].isna().all():
            per_region[region_name] = {"signal": None, "reason": "no_data", "weight": eff_weight}
            continue

        latest    = df.iloc[-1]
        cloud_pct = float(latest.get("cloud_cover_pct") or 0.0)

        # Cloud discount
        if cloud_pct > CLOUD_DISCOUNT_THRESHOLD:
            discount = max(1.0 - (cloud_pct - CLOUD_DISCOUNT_THRESHOLD) / 100.0, 0.2)
        else:
            discount = 1.0

        # 4-week rolling NDVI change
        rolling_change = latest.get("rolling_4wk_change")
        if pd.isna(rolling_change) and len(df) >= 2:
            vals = df["mean_ndvi"].dropna()
            rolling_change = float(vals.iloc[-1] - vals.iloc[0]) if len(vals) >= 2 else None

        if rolling_change is None or pd.isna(rolling_change):
            per_region[region_name] = {"signal": None, "reason": "no_history", "weight": eff_weight}
            continue

        # Historical z-score normalisation
        hist = conn.execute("""
            SELECT rolling_4wk_change FROM ndvi_weekly
            WHERE region = ? AND date < ? AND rolling_4wk_change IS NOT NULL
            ORDER BY date DESC LIMIT ?
        """, [region_name, as_of, NORM_WINDOW_WEEKS]).df()

        if len(hist) >= 10:
            h    = hist["rolling_4wk_change"].dropna()
            std  = h.std()
            z    = (rolling_change - h.mean()) / std if std > 1e-6 else rolling_change * 10
        else:
            z = rolling_change * 10

        # Invert: declining NDVI (negative change) → positive signal
        region_signal = float(-np.tanh(z / 2.0) * discount)

        weighted_sum  += region_signal * eff_weight
        total_weight  += eff_weight
        valid_regions += 1
        per_region[region_name] = {
            "signal":         region_signal,
            "rolling_change": float(rolling_change),
            "zscore":         float(z),
            "cloud_discount": discount,
            "weight":         eff_weight,
            "mean_ndvi":      float(latest["mean_ndvi"]) if pd.notna(latest.get("mean_ndvi")) else None,
        }

    if valid_regions < MIN_VALID_REGIONS:
        logger.bind(module="ndvi_signal", date=str(as_of)).warning(
            f"Only {valid_regions} valid regions (need {MIN_VALID_REGIONS}) → neutral")
        return 0.0, {"signal": 0.0, "reason": "insufficient_regions",
                     "valid_regions": valid_regions, "per_region": per_region}

    final = float(np.clip(weighted_sum / total_weight, -1.0, 1.0))
    logger.bind(module="ndvi_signal", date=str(as_of)).info(
        f"NDVI signal={final:.3f}, {valid_regions}/{len(regions_config)} regions")

    return final, {
        "signal": final, "valid_regions": valid_regions,
        "total_regions": len(regions_config),
        "confidence": valid_regions / len(regions_config),
        "per_region": per_region, "as_of_date": str(as_of),
    }
