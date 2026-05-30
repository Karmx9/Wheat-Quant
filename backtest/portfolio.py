"""
backtest/portfolio.py — Portfolio state management for backtesting.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import pandas as pd


@dataclass
class PortfolioState:
    """Snapshot of portfolio at a point in time."""
    cash:         float = 100_000.0
    shares:       float = 0.0
    direction:    str   = "NEUTRAL"   # LONG | SHORT | NEUTRAL
    entry_price:  Optional[float] = None
    entry_date:   Optional[date]  = None
    peak_nav:     float = 100_000.0
    weeks_held:   int   = 0


class Portfolio:
    """
    Manages NAV accounting and trade records for the backtest engine.

    All fills are assumed at next-bar open (no lookahead).
    """

    def __init__(self, initial_capital: float = 100_000.0,
                 slippage_pct: float = 0.001,
                 commission_per_share: float = 0.01):
        self._state   = PortfolioState(cash=initial_capital,
                                        peak_nav=initial_capital)
        self._initial = initial_capital
        self._slippage = slippage_pct
        self._commission = commission_per_share

        self._nav_series: list[dict] = []
        self._trades:     list[dict] = []

    # ── Properties ─────────────────────────────────────────────────────────
    @property
    def state(self) -> PortfolioState:
        return self._state

    @property
    def cash(self) -> float:
        return self._state.cash

    @property
    def direction(self) -> str:
        return self._state.direction

    def get_nav(self, current_price: float) -> float:
        """Mark-to-market NAV."""
        return self._state.cash + self._state.shares * current_price

    def get_drawdown(self, current_price: float) -> float:
        """Current drawdown as positive fraction from peak."""
        nav = self.get_nav(current_price)
        peak = self._state.peak_nav
        return max(0.0, (peak - nav) / peak) if peak > 0 else 0.0

    # ── Trade execution ─────────────────────────────────────────────────────
    def _apply_slippage(self, price: float, is_buy: bool) -> float:
        return price * (1 + self._slippage) if is_buy else price * (1 - self._slippage)

    def _commission_cost(self, shares: float, price: float) -> float:
        flat = 1.0
        pct  = 0.0005 * abs(shares) * price
        return flat + pct

    def open_position(self, target_date: date, fill_price: float,
                      direction: str, target_shares: float) -> None:
        """Open or resize a position at fill_price."""
        s = self._state
        fill = self._apply_slippage(fill_price, is_buy=(direction == "LONG"))
        shares = abs(target_shares) if direction == "LONG" else -abs(target_shares)
        cost = shares * fill + self._commission_cost(shares, fill)

        # Close any existing position first
        if s.shares != 0:
            self.close_position(target_date, fill_price, reason="resize")

        s.shares     = shares
        s.cash      -= cost
        s.direction  = direction
        s.entry_price = fill_price
        s.entry_date  = target_date
        s.weeks_held  = 0

        self._trades.append({
            "date":      target_date,
            "action":    "OPEN",
            "direction": direction,
            "shares":    shares,
            "price":     fill_price,
            "fill":      fill,
            "commission": self._commission_cost(shares, fill),
        })

    def close_position(self, target_date: date, fill_price: float,
                       reason: str = "signal") -> float:
        """Close current position. Returns realised PnL."""
        s = self._state
        if s.shares == 0:
            return 0.0
        fill   = self._apply_slippage(fill_price, is_buy=(s.shares < 0))
        pnl    = s.shares * (fill - (s.entry_price or fill))
        comm   = self._commission_cost(s.shares, fill)
        proceeds = s.shares * fill - comm

        s.cash   += proceeds
        nav_after = s.cash          # shares now 0
        if nav_after > s.peak_nav:
            s.peak_nav = nav_after

        self._trades.append({
            "date":       target_date,
            "action":     "CLOSE",
            "direction":  s.direction,
            "shares":     -s.shares,
            "price":      fill_price,
            "fill":       fill,
            "pnl":        pnl,
            "reason":     reason,
            "weeks_held": s.weeks_held,
            "commission": comm,
        })

        s.shares     = 0.0
        s.direction  = "NEUTRAL"
        s.entry_price = None
        s.entry_date  = None
        s.weeks_held  = 0
        return pnl

    # ── NAV recording ───────────────────────────────────────────────────────
    def record_nav(self, record_date: date, current_price: float,
                   composite_score: float = 0.0) -> None:
        nav = self.get_nav(current_price)
        if nav > self._state.peak_nav:
            self._state.peak_nav = nav
        if self._state.shares != 0:
            self._state.weeks_held += 1
        self._nav_series.append({
            "date":            record_date,
            "nav":             nav,
            "cash":            self._state.cash,
            "shares":          self._state.shares,
            "price":           current_price,
            "composite_score": composite_score,
            "drawdown":        self.get_drawdown(current_price),
        })

    # ── Accessors ───────────────────────────────────────────────────────────
    def get_nav_series(self) -> pd.DataFrame:
        return pd.DataFrame(self._nav_series).set_index("date") if self._nav_series else pd.DataFrame()

    def get_trades(self) -> pd.DataFrame:
        return pd.DataFrame(self._trades) if self._trades else pd.DataFrame()

    @property
    def initial_capital(self) -> float:
        return self._initial
