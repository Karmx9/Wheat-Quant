"""
signals/seasonal_signal.py — Wheat seasonal price-pressure signal.

Signal range: [-0.5, +0.5]   (intentionally narrow — seasonal is secondary)
  +0.5 = peak supply-risk season (May heading stress)
  -0.5 = peak harvest / harvest pressure (Jul–Aug)
   0.0 = neutral shoulder months

Monthly base factors:
  Jan +0.10  (weather uncertainty, Northern Hemisphere dormancy)
  Feb +0.15
  Mar +0.20  (spring planting concerns)
  Apr +0.35  (winter wheat heading begins)
  May +0.40  (heading / flowering = peak stress window)
  Jun +0.20  (soft red winter harvest starts)
  Jul -0.20  (US harvest in full swing)
  Aug -0.30  (global supply assessments, Southern Hemisphere planting)
  Sep -0.10  (HRW seeding begins, prices stabilise)
  Oct  0.00  (neutral)
  Nov +0.05  (early weather concerns, export pace)
  Dec +0.10  (northern dormancy, reduced visibility)

Smoothed with a 3-month centred simple moving average so the
signal transitions gradually rather than step-jumping month to month.
"""
from __future__ import annotations

from datetime import datetime, date

import numpy as np
from loguru import logger

# Raw monthly factor (1-indexed: index 0 unused)
_MONTHLY_FACTOR: dict[int, float] = {
    1:  0.10,
    2:  0.15,
    3:  0.20,
    4:  0.35,
    5:  0.40,
    6:  0.20,
    7: -0.20,
    8: -0.30,
    9: -0.10,
    10:  0.00,
    11:  0.05,
    12:  0.10,
}

# Pre-compute 3-month centred average (wraps around year boundary)
def _build_smoothed_factors() -> dict[int, float]:
    smoothed: dict[int, float] = {}
    for m in range(1, 13):
        prev_m = (m - 2) % 12 + 1
        next_m = m % 12 + 1
        smoothed[m] = (_MONTHLY_FACTOR[prev_m] + _MONTHLY_FACTOR[m] + _MONTHLY_FACTOR[next_m]) / 3.0
    return smoothed

_SMOOTHED: dict[int, float] = _build_smoothed_factors()


def compute_seasonal_signal(as_of_date: datetime) -> tuple[float, dict]:
    """
    Return seasonal signal for as_of_date.

    Returns:
        (signal_value, metadata_dict)
    """
    as_of = as_of_date.date() if isinstance(as_of_date, datetime) else as_of_date
    month = as_of.month

    raw_factor      = _MONTHLY_FACTOR[month]
    smoothed_factor = _SMOOTHED[month]

    # Clamp to stated range
    final = float(np.clip(smoothed_factor, -0.5, 0.5))

    logger.bind(module="seasonal_signal", date=str(as_of)).debug(
        f"Seasonal signal={final:.3f} (raw={raw_factor:.3f}), month={month}")

    return final, {
        "signal":          final,
        "month":           month,
        "raw_factor":      raw_factor,
        "smoothed_factor": smoothed_factor,
        "as_of_date":      str(as_of),
    }
