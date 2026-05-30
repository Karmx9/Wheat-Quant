"""
signals/weather_signal.py — Weather and drought deterioration signal.

Signal range: [-1, +1]
  +1  = severe drought stress in critical growing regions (max bullish wheat)
  -1  = exceptional moisture / no drought (max bearish wheat)
   0  = neutral

Logic:
  1. Kansas/OK drought monitor (D2+): 80% weight of US component
  2. Black Sea SPEI proxy: 20% weight of US component
  3. Out-of-season (non-critical months): apply 50% discount
  4. Heading-stage bonus: add +0.2 if Kansas heading-stage stress active
  5. SPEI < -1.0 ⟹ mild bullish (+0.2) even without drought classification
"""
from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

import duckdb

# D2+ drought threshold bands (pct of region in D2/D3/D4)
SEVERE_DROUGHT_THRESHOLD  = 30.0   # > 30 % → strong bullish signal
MODERATE_DROUGHT_THRESHOLD = 15.0  # 15-30 % → moderate bullish signal

# Regional weights within the composite
US_REGION_WEIGHT     = 0.80   # kansas_oklahoma
BLACKSEA_WEIGHT      = 0.20   # black_sea proxy via SPEI

OUT_OF_SEASON_DISCOUNT = 0.50
HEADING_STAGE_BONUS    = 0.20
SPEI_MILD_THRESHOLD    = -1.0  # SPEI below this → mild bullish (+0.2)


def _load_weather(conn: duckdb.DuckDBPyConnection, region: str,
                  as_of: date) -> Optional[pd.Series]:
    """Load most recent weather row up to (not including) as_of."""
    cutoff = as_of - timedelta(days=1)
    start  = as_of - timedelta(weeks=4)
    df = conn.execute("""
        SELECT date, precip_30d_mm, temp_avg_c, et_30d_mm,
               spei_proxy, drought_d2_plus_pct, heading_stage_stress
        FROM weather_weekly
        WHERE region = ? AND date <= ? AND date >= ?
        ORDER BY date DESC LIMIT 1
    """, [region, cutoff, start]).df()
    if df.empty:
        return None
    return df.iloc[0]


def _drought_to_signal(drought_pct: Optional[float]) -> float:
    """Convert D2+ area coverage percentage to a raw signal value."""
    if drought_pct is None or np.isnan(drought_pct):
        return 0.0
    if drought_pct > SEVERE_DROUGHT_THRESHOLD:
        # Scale from +0.8 at threshold to +1.0 at 100%
        excess = min(drought_pct - SEVERE_DROUGHT_THRESHOLD, 70.0) / 70.0
        return 0.8 + 0.2 * excess
    elif drought_pct > MODERATE_DROUGHT_THRESHOLD:
        # Scale from +0.3 at lower bound to +0.8 at upper bound
        frac = (drought_pct - MODERATE_DROUGHT_THRESHOLD) / (SEVERE_DROUGHT_THRESHOLD - MODERATE_DROUGHT_THRESHOLD)
        return 0.3 + 0.5 * frac
    else:
        # Below moderate threshold — mild or no signal
        return min(drought_pct / MODERATE_DROUGHT_THRESHOLD * 0.3, 0.3)


def _spei_to_signal(spei: Optional[float]) -> float:
    """Convert SPEI proxy to partial signal. Only triggers mild bullish."""
    if spei is None or np.isnan(spei):
        return 0.0
    if spei < SPEI_MILD_THRESHOLD:
        # Negative SPEI = drought stress = bullish wheat
        return min(-spei / 2.0, 0.5)
    elif spei > 1.0:
        # Positive SPEI = abundant moisture = bearish wheat
        return max(-spei / 4.0, -0.3)
    return 0.0


def compute_weather_signal(as_of_date: datetime,
                            conn: duckdb.DuckDBPyConnection,
                            regions_config: dict | None = None) -> tuple[float, dict]:
    """
    Compute the weather/drought signal for as_of_date.

    Returns:
        (signal_value, metadata_dict)
    """
    if regions_config is None:
        import yaml
        with open("config/regions.yaml") as f:
            regions_config = yaml.safe_load(f)["regions"]

    as_of = as_of_date.date() if isinstance(as_of_date, datetime) else as_of_date
    month = as_of.month

    # --- Kansas / Oklahoma (US) component ---
    ks_row = _load_weather(conn, "kansas_oklahoma", as_of)
    per_region: dict = {}

    if ks_row is not None:
        drought_pct     = ks_row.get("drought_d2_plus_pct")
        heading_stress  = bool(ks_row.get("heading_stage_stress", False))
        spei_proxy      = ks_row.get("spei_proxy")

        us_drought_sig  = _drought_to_signal(float(drought_pct) if pd.notna(drought_pct) else None)
        us_spei_contrib = _spei_to_signal(float(spei_proxy) if pd.notna(spei_proxy) else None)

        # Use SPEI to supplement drought monitor
        us_raw = us_drought_sig if us_drought_sig != 0.0 else us_spei_contrib

        per_region["kansas_oklahoma"] = {
            "drought_d2_plus_pct": float(drought_pct) if pd.notna(drought_pct) else None,
            "spei_proxy":          float(spei_proxy)  if pd.notna(spei_proxy)  else None,
            "heading_stage_stress": heading_stress,
            "raw_signal":          us_raw,
        }
    else:
        us_raw          = 0.0
        heading_stress  = False
        per_region["kansas_oklahoma"] = {"raw_signal": None, "reason": "no_data"}

    # --- Black Sea component (SPEI only — no USDM) ---
    bs_row = _load_weather(conn, "black_sea", as_of)
    if bs_row is not None:
        bs_spei   = bs_row.get("spei_proxy")
        bs_signal = _spei_to_signal(float(bs_spei) if pd.notna(bs_spei) else None)
        per_region["black_sea"] = {
            "spei_proxy": float(bs_spei) if pd.notna(bs_spei) else None,
            "raw_signal": bs_signal,
        }
    else:
        bs_signal = 0.0
        per_region["black_sea"] = {"raw_signal": None, "reason": "no_data"}

    # --- Composite ---
    composite_raw = US_REGION_WEIGHT * us_raw + BLACKSEA_WEIGHT * bs_signal

    # Critical-month check (union of critical months across configured regions)
    all_crit = set()
    for cfg in regions_config.values():
        all_crit.update(cfg.get("critical_months", []))
    in_critical_month = month in all_crit

    # Out-of-season discount
    if not in_critical_month:
        composite_raw *= OUT_OF_SEASON_DISCOUNT

    # Heading-stage bonus
    if heading_stress:
        composite_raw = min(composite_raw + HEADING_STAGE_BONUS, 1.0)

    final = float(np.clip(composite_raw, -1.0, 1.0))
    logger.bind(module="weather_signal", date=str(as_of)).info(
        f"Weather signal={final:.3f}, heading_stress={heading_stress}, "
        f"in_critical={in_critical_month}")

    return final, {
        "signal":              final,
        "in_critical_month":   in_critical_month,
        "heading_stage_stress": heading_stress,
        "us_raw":              us_raw,
        "bs_signal":           bs_signal,
        "per_region":          per_region,
        "as_of_date":          str(as_of),
    }
