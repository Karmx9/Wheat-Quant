"""
signals/composite.py — Composite signal and position determination.

This module is the core trading logic of the wheat quant system.
It aggregates the four alternative-data signals into a single
directional position: LONG | NEUTRAL | SHORT.

Signal weights (sum = 1.0):
  NDVI        35 %
  Weather     30 %
  COT         25 %
  Trends      10 %

Seasonal signal acts as a ±0.5 modifier applied AFTER normalisation
(not included in the weight sum — it shifts the threshold instead).

Position rules:
  composite_score > +LONG_THRESHOLD  → LONG
  composite_score < -SHORT_THRESHOLD → SHORT
  otherwise                          → NEUTRAL

Hysteresis:
  A new direction must be confirmed for CONSECUTIVE_WEEKS_REQUIRED
  successive weekly reads before position changes.  This prevents
  whipsaw from noisy data.

Confidence:
  Fraction of available signals that agree on the final direction.
  Below MIN_CONFIDENCE the position is forced to NEUTRAL.

Minimum signals:
  At least MIN_SIGNALS_REQUIRED signals must have produced a
  non-None value; otherwise position = NEUTRAL.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from typing import Literal, Optional

import numpy as np
import pandas as pd
from loguru import logger

import duckdb

from signals.ndvi_signal    import compute_ndvi_signal
from signals.weather_signal import compute_weather_signal
from signals.cot_signal     import compute_cot_signal
from signals.trends_signal  import compute_trends_signal
from signals.seasonal_signal import compute_seasonal_signal

# ── Signal weights ──────────────────────────────────────────────────────────
SIGNAL_WEIGHTS: dict[str, float] = {
    "ndvi":    0.35,
    "weather": 0.30,
    "cot":     0.25,
    "trends":  0.10,
}

# ── Position thresholds ─────────────────────────────────────────────────────
LONG_THRESHOLD  = 0.30
SHORT_THRESHOLD = 0.30   # applied to negative composite

# ── Hysteresis / dual confirmation ──────────────────────────────────────────
CONSECUTIVE_WEEKS_REQUIRED = 2
HYSTERESIS_BAND            = 0.05   # direction must exceed threshold by this much to flip

# ── Confidence & availability gates ─────────────────────────────────────────
MIN_SIGNALS_REQUIRED = 3            # out of 4 signals must have data
MIN_CONFIDENCE       = 0.50         # fraction of signals agreeing with position

# ── Drawdown size scalars ────────────────────────────────────────────────────
DRAWDOWN_SIZE_SCALARS = [
    (0.15, 0.0),    # ≥ 15% drawdown → halt (0% size)
    (0.12, 0.25),   # ≥ 12% drawdown → 25% size
    (0.08, 0.50),   # ≥  8% drawdown → 50% size
]

Position = Literal["LONG", "SHORT", "NEUTRAL"]


@dataclass
class SignalState:
    """Tracks hysteresis state between weekly runs (held in DuckDB)."""
    consecutive_readings: int       = 0
    last_proposed:        str       = "NEUTRAL"   # direction proposed last week
    last_confirmed:       str       = "NEUTRAL"   # last confirmed (acted) position


def _load_signal_state(conn: duckdb.DuckDBPyConnection) -> SignalState:
    """Read hysteresis state from signal_history table."""
    try:
        df = conn.execute("""
            SELECT consecutive_readings, proposed_position, confirmed_position
            FROM signal_history
            ORDER BY as_of_date DESC LIMIT 1
        """).df()
        if df.empty:
            return SignalState()
        row = df.iloc[0]
        return SignalState(
            consecutive_readings = int(row.get("consecutive_readings", 0)),
            last_proposed        = str(row.get("proposed_position", "NEUTRAL")),
            last_confirmed       = str(row.get("confirmed_position", "NEUTRAL")),
        )
    except Exception:
        return SignalState()


def _save_signal_history(conn: duckdb.DuckDBPyConnection,
                         as_of: date,
                         composite_score: float,
                         proposed:        Position,
                         confirmed:       Position,
                         consecutive:     int,
                         meta:            dict) -> None:
    """Upsert one row in signal_history."""
    try:
        conn.execute("""
            INSERT OR REPLACE INTO signal_history
                (as_of_date, composite_score, proposed_position, confirmed_position,
                 consecutive_readings, ndvi_signal, weather_signal, cot_signal,
                 trends_signal, seasonal_signal, confidence, signals_available,
                 metadata_json, ingested_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, current_timestamp)
        """, [
            as_of, composite_score,
            proposed, confirmed, consecutive,
            meta.get("ndvi"),
            meta.get("weather"),
            meta.get("cot"),
            meta.get("trends"),
            meta.get("seasonal"),
            meta.get("confidence"),
            meta.get("signals_available"),
            json.dumps(meta, default=str),
        ])
    except Exception as exc:
        logger.bind(module="composite").warning(f"Could not save signal history: {exc}")


def _compute_size_scalar(drawdown_pct: float) -> float:
    """
    Convert current drawdown to a position size multiplier.

    drawdown_pct: positive number, e.g. 0.10 = 10% drawdown.
    Returns scalar in [0, 1].
    """
    for threshold, scalar in DRAWDOWN_SIZE_SCALARS:
        if drawdown_pct >= threshold:
            return scalar
    return 1.0


def _determine_position(score: float,
                         state: SignalState,
                         confidence: float,
                         signals_available: int) -> tuple[Position, SignalState]:
    """
    Apply thresholds, hysteresis, and confidence gate to produce a position.

    Returns: (confirmed_position, updated_state)
    """
    # Insufficient data gate
    if signals_available < MIN_SIGNALS_REQUIRED:
        new_state = SignalState(
            consecutive_readings = 0,
            last_proposed        = "NEUTRAL",
            last_confirmed       = state.last_confirmed,
        )
        return "NEUTRAL", new_state

    # Confidence gate
    if confidence < MIN_CONFIDENCE:
        new_state = SignalState(
            consecutive_readings = 0,
            last_proposed        = "NEUTRAL",
            last_confirmed       = state.last_confirmed,
        )
        return "NEUTRAL", new_state

    # Raw direction from score
    if score > LONG_THRESHOLD:
        proposed: Position = "LONG"
    elif score < -SHORT_THRESHOLD:
        proposed = "SHORT"
    else:
        proposed = "NEUTRAL"

    # Hysteresis: only flip if proposed has persisted long enough
    if proposed == state.last_proposed:
        new_consecutive = state.consecutive_readings + 1
    else:
        new_consecutive = 1   # reset streak

    # Confirm if streak meets threshold
    if new_consecutive >= CONSECUTIVE_WEEKS_REQUIRED:
        # Also enforce hysteresis band when flipping direction
        if proposed != state.last_confirmed:
            # Must exceed threshold by HYSTERESIS_BAND to actually flip
            if proposed == "LONG"  and score < LONG_THRESHOLD  + HYSTERESIS_BAND:
                confirmed = state.last_confirmed
            elif proposed == "SHORT" and score > -(SHORT_THRESHOLD + HYSTERESIS_BAND):
                confirmed = state.last_confirmed
            else:
                confirmed = proposed
        else:
            confirmed = proposed   # no flip needed; maintain current
    else:
        confirmed = state.last_confirmed   # streak not met; hold previous

    new_state = SignalState(
        consecutive_readings = new_consecutive,
        last_proposed        = proposed,
        last_confirmed       = confirmed,
    )
    return confirmed, new_state


def compute_composite_signal(
    as_of_date:    datetime,
    conn:          duckdb.DuckDBPyConnection,
    regions_config: dict | None = None,
    drawdown_pct:  float = 0.0,
    persist:       bool  = True,
) -> dict:
    """
    Compute the full composite signal and return trading decision.

    Args:
        as_of_date:     Reference date (no-lookahead enforced per sub-signal).
        conn:           DuckDB connection.
        regions_config: Region config dict (loaded from YAML if None).
        drawdown_pct:   Current portfolio drawdown as fraction (e.g. 0.10 = 10%).
        persist:        Whether to write result to signal_history table.

    Returns:
        {
          "position":          "LONG" | "SHORT" | "NEUTRAL",
          "composite_score":   float in [-1, +1],
          "confidence":        float in [0, 1],
          "signals_available": int (0-4),
          "size_scalar":       float (position size multiplier),
          "signal_breakdown":  {name: {"value": float, "weight": float, "meta": dict}},
          "seasonal_adjustment": float,
          "proposed_position": str,
          "consecutive_readings": int,
          "as_of_date":        str,
        }
    """
    if regions_config is None:
        import yaml
        with open("config/regions.yaml") as f:
            regions_config = yaml.safe_load(f)["regions"]

    as_of = as_of_date.date() if isinstance(as_of_date, datetime) else as_of_date

    # ── Compute individual signals ───────────────────────────────────────────
    signal_results: dict[str, tuple[float | None, dict]] = {}

    try:
        ndvi_val, ndvi_meta = compute_ndvi_signal(as_of_date, conn, regions_config)
        signal_results["ndvi"] = (ndvi_val, ndvi_meta)
    except Exception as exc:
        logger.bind(module="composite").warning(f"NDVI signal failed: {exc}")
        signal_results["ndvi"] = (None, {"error": str(exc)})

    try:
        wx_val, wx_meta = compute_weather_signal(as_of_date, conn, regions_config)
        signal_results["weather"] = (wx_val, wx_meta)
    except Exception as exc:
        logger.bind(module="composite").warning(f"Weather signal failed: {exc}")
        signal_results["weather"] = (None, {"error": str(exc)})

    try:
        cot_val, cot_meta = compute_cot_signal(as_of_date, conn)
        signal_results["cot"] = (cot_val, cot_meta)
    except Exception as exc:
        logger.bind(module="composite").warning(f"COT signal failed: {exc}")
        signal_results["cot"] = (None, {"error": str(exc)})

    try:
        tr_val, tr_meta = compute_trends_signal(as_of_date, conn)
        signal_results["trends"] = (tr_val, tr_meta)
    except Exception as exc:
        logger.bind(module="composite").warning(f"Trends signal failed: {exc}")
        signal_results["trends"] = (None, {"error": str(exc)})

    try:
        seas_val, seas_meta = compute_seasonal_signal(as_of_date)
    except Exception as exc:
        logger.bind(module="composite").warning(f"Seasonal signal failed: {exc}")
        seas_val, seas_meta = 0.0, {"error": str(exc)}

    # ── Weighted composite (seasonal not in weight sum) ──────────────────────
    weighted_sum  = 0.0
    used_weight   = 0.0
    signals_available = 0
    signal_breakdown: dict = {}

    for name, (val, meta) in signal_results.items():
        w = SIGNAL_WEIGHTS[name]
        if val is not None and not (isinstance(val, float) and np.isnan(val)):
            weighted_sum      += val * w
            used_weight       += w
            signals_available += 1
            signal_breakdown[name] = {"value": val, "weight": w, "meta": meta}
        else:
            signal_breakdown[name] = {"value": None, "weight": w, "meta": meta}

    # Normalise by used weight so missing signals don't dilute
    if used_weight > 0:
        normalised_composite = weighted_sum / used_weight
    else:
        normalised_composite = 0.0

    # Apply seasonal as additive adjustment (capped so total stays in [-1, +1])
    seasonal_adj      = float(seas_val)
    composite_score   = float(np.clip(normalised_composite + seasonal_adj * 0.5,
                                       -1.0, 1.0))

    # ── Confidence: fraction of available signals agreeing with direction ────
    if signals_available == 0:
        confidence = 0.0
    else:
        raw_direction = np.sign(composite_score) if abs(composite_score) > 0.01 else 0
        agreeing = sum(
            1 for name, d in signal_breakdown.items()
            if d["value"] is not None and np.sign(d["value"]) == raw_direction
        )
        confidence = agreeing / signals_available

    # ── Hysteresis state ─────────────────────────────────────────────────────
    state = _load_signal_state(conn)
    confirmed_position, new_state = _determine_position(
        composite_score, state, confidence, signals_available
    )

    # ── Drawdown scalar ──────────────────────────────────────────────────────
    size_scalar = _compute_size_scalar(drawdown_pct)
    if confirmed_position == "NEUTRAL":
        size_scalar = 0.0

    # ── Persist ──────────────────────────────────────────────────────────────
    meta_payload = {
        "ndvi":              signal_breakdown.get("ndvi",    {}).get("value"),
        "weather":           signal_breakdown.get("weather", {}).get("value"),
        "cot":               signal_breakdown.get("cot",     {}).get("value"),
        "trends":            signal_breakdown.get("trends",  {}).get("value"),
        "seasonal":          seas_val,
        "confidence":        confidence,
        "signals_available": signals_available,
        "signal_breakdown":  {k: v for k, v in signal_breakdown.items()},
        "drawdown_pct":      drawdown_pct,
        "size_scalar":       size_scalar,
    }

    if persist:
        _save_signal_history(
            conn, as_of,
            composite_score,
            new_state.last_proposed,
            confirmed_position,
            new_state.consecutive_readings,
            meta_payload,
        )

    logger.bind(module="composite", date=str(as_of)).info(
        f"Composite={composite_score:+.3f} → {confirmed_position} "
        f"(confidence={confidence:.0%}, avail={signals_available}/4, "
        f"size_scalar={size_scalar:.2f})")

    return {
        "position":              confirmed_position,
        "composite_score":       composite_score,
        "confidence":            confidence,
        "signals_available":     signals_available,
        "size_scalar":           size_scalar,
        "signal_breakdown":      signal_breakdown,
        "seasonal_adjustment":   seasonal_adj,
        "seasonal_meta":         seas_meta,
        "proposed_position":     new_state.last_proposed,
        "consecutive_readings":  new_state.consecutive_readings,
        "as_of_date":            str(as_of),
        "normalised_composite":  normalised_composite,
    }
