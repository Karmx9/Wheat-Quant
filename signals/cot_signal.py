"""
signals/cot_signal.py — CFTC Commitment of Traders positioning signal.

Signal range: [-1, +1]
  +1  = commercials heavily net long / specs at extremes (max bullish)
  -1  = commercials heavily net short / specs max long  (max bearish)
   0  = neutral / no data

Formula:
  region_signal = 0.70 * tanh(comm_zscore / 1.5)
                - 0.30 * tanh(spec_zscore / 1.5)

Lag:  COT report is released Friday 15:30 ET for the prior Tuesday.
      We apply T-1 day lag — use the latest report whose date < as_of.

Anti-lookahead: SQL filter `report_date < as_of` (not <=).
"""
from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

import duckdb

COMM_WEIGHT = 0.70
SPEC_WEIGHT = 0.30
TANH_SCALE  = 1.5    # softer than 1.0; avoids hard rail at z=±2

# Extreme-positioning flags threshold (z-score)
EXTREME_SPEC_Z   = 2.0
COMMERCIAL_BULL_Z = 1.5


def _load_cot(conn: duckdb.DuckDBPyConnection, as_of: date) -> Optional[pd.Series]:
    """Return latest COT row strictly before as_of (COT lag = 1 day)."""
    lag_date = as_of - timedelta(days=1)
    df = conn.execute("""
        SELECT report_date,
               net_commercial, net_noncommercial,
               comm_zscore_52w, spec_zscore_52w,
               extreme_spec_long, commercial_bullish,
               commercial_net_pct, noncommercial_long, noncommercial_short
        FROM cot_weekly
        WHERE report_date < ?
        ORDER BY report_date DESC
        LIMIT 1
    """, [lag_date]).df()
    if df.empty:
        return None
    return df.iloc[0]


def compute_cot_signal(as_of_date: datetime,
                       conn: duckdb.DuckDBPyConnection) -> tuple[float, dict]:
    """
    Compute the COT positioning signal for as_of_date.

    Returns:
        (signal_value, metadata_dict)
    """
    as_of = as_of_date.date() if isinstance(as_of_date, datetime) else as_of_date

    row = _load_cot(conn, as_of)
    if row is None:
        logger.bind(module="cot_signal", date=str(as_of)).warning("No COT data → neutral")
        return 0.0, {"signal": 0.0, "reason": "no_data", "as_of_date": str(as_of)}

    comm_z = row.get("comm_zscore_52w")
    spec_z = row.get("spec_zscore_52w")

    # Fall back to raw net positions if z-scores not available
    if pd.isna(comm_z) or pd.isna(spec_z):
        net_comm = row.get("net_commercial")
        net_spec = row.get("net_noncommercial")
        if pd.isna(net_comm) or pd.isna(net_spec):
            logger.bind(module="cot_signal", date=str(as_of)).warning(
                "COT z-scores and raw nets both missing → neutral")
            return 0.0, {"signal": 0.0, "reason": "no_zscore", "as_of_date": str(as_of)}
        # Use raw as crude z-proxy (divide by typical open interest ≈ 200 000)
        comm_z = float(net_comm) / 200_000.0 * 2.0
        spec_z = float(net_spec) / 200_000.0 * 2.0
    else:
        comm_z = float(comm_z)
        spec_z = float(spec_z)

    # Core formula
    # Commercial long = bullish (producers hedging short only when they expect lower prices)
    # Spec long extreme = contrarian bearish signal (crowded trade)
    comm_component = COMM_WEIGHT * float(np.tanh(comm_z / TANH_SCALE))
    spec_component = SPEC_WEIGHT * float(np.tanh(spec_z / TANH_SCALE))
    raw_signal     = comm_component - spec_component

    final = float(np.clip(raw_signal, -1.0, 1.0))

    extreme_spec_long  = bool(row.get("extreme_spec_long", False))
    commercial_bullish = bool(row.get("commercial_bullish", False))

    # Format z-scores for logging (handle NaN)
    comm_z_str = f"{comm_z:.2f}" if pd.notna(comm_z) else "N/A"
    spec_z_str = f"{spec_z:.2f}" if pd.notna(spec_z) else "N/A"

    logger.bind(module="cot_signal", date=str(as_of)).info(
        f"COT signal={final:.3f}, comm_z={comm_z_str}, spec_z={spec_z_str}, "
        f"extreme_spec={extreme_spec_long}, comm_bullish={commercial_bullish}")

    return final, {
        "signal":              final,
        "comm_zscore":         comm_z,
        "spec_zscore":         spec_z,
        "comm_component":      comm_component,
        "spec_component":      spec_component,
        "extreme_spec_long":   extreme_spec_long,
        "commercial_bullish":  commercial_bullish,
        "report_date":         str(row.get("report_date", "")),
        "as_of_date":          str(as_of),
    }
