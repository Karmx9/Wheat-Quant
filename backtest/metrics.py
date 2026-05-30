"""
backtest/metrics.py — Performance metrics computation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from typing import Optional


def _annual_factor(freq: str = "W") -> float:
    """Annualisation factor given return frequency."""
    return {"D": 252.0, "W": 52.0, "M": 12.0}.get(freq, 52.0)


def compute_returns(nav: pd.Series) -> pd.Series:
    return nav.pct_change().dropna()


def sharpe_ratio(returns: pd.Series, freq: str = "W", rf: float = 0.04) -> float:
    ann = _annual_factor(freq)
    rf_weekly = (1 + rf) ** (1 / ann) - 1
    excess = returns - rf_weekly
    if returns.std() < 1e-9:
        return 0.0
    return float(excess.mean() / excess.std() * np.sqrt(ann))


def sortino_ratio(returns: pd.Series, freq: str = "W", rf: float = 0.04) -> float:
    ann = _annual_factor(freq)
    rf_weekly = (1 + rf) ** (1 / ann) - 1
    excess = returns - rf_weekly
    downside = excess[excess < 0]
    dd_std = downside.std()
    if dd_std < 1e-9:
        return 0.0
    return float(excess.mean() / dd_std * np.sqrt(ann))


def max_drawdown(nav: pd.Series) -> float:
    """Maximum drawdown as positive fraction."""
    peak = nav.cummax()
    dd   = (nav - peak) / peak
    return float(-dd.min())


def calmar_ratio(returns: pd.Series, nav: pd.Series, freq: str = "W") -> float:
    ann = _annual_factor(freq)
    ann_return = (1 + returns.mean()) ** ann - 1
    mdd = max_drawdown(nav)
    return float(ann_return / mdd) if mdd > 1e-6 else 0.0


def omega_ratio(returns: pd.Series, threshold: float = 0.0) -> float:
    gains  = (returns[returns > threshold] - threshold).sum()
    losses = (threshold - returns[returns < threshold]).sum()
    return float(gains / losses) if losses > 1e-9 else float("inf")


def var_cvar(returns: pd.Series, confidence: float = 0.95) -> tuple[float, float]:
    """Returns (VaR, CVaR) at given confidence level (as positive numbers)."""
    var  = float(-np.percentile(returns, (1 - confidence) * 100))
    cvar = float(-returns[returns <= -var].mean()) if len(returns[returns <= -var]) else var
    return var, cvar


def win_rate(trades: pd.DataFrame) -> float:
    closes = trades[trades["action"] == "CLOSE"] if "action" in trades.columns else trades
    if closes.empty:
        return 0.0
    winners = (closes["pnl"] > 0).sum()
    return float(winners / len(closes))


def profit_factor(trades: pd.DataFrame) -> float:
    closes = trades[trades["action"] == "CLOSE"] if "action" in trades.columns else trades
    if closes.empty:
        return 0.0
    gross_profit = closes[closes["pnl"] > 0]["pnl"].sum()
    gross_loss   = (-closes[closes["pnl"] < 0]["pnl"]).sum()
    return float(gross_profit / gross_loss) if gross_loss > 1e-9 else float("inf")


def avg_mae_mfe(trades: pd.DataFrame) -> tuple[float, float]:
    """Average maximum adverse / favourable excursion from trade records."""
    mae = float(trades.get("mae", pd.Series([0.0])).mean()) if "mae" in trades.columns else 0.0
    mfe = float(trades.get("mfe", pd.Series([0.0])).mean()) if "mfe" in trades.columns else 0.0
    return mae, mfe


def benchmark_metrics(portfolio_returns: pd.Series,
                      benchmark_returns:  pd.Series,
                      freq: str = "W",
                      rf: float = 0.04) -> dict:
    """Alpha, beta, information ratio, up/down capture."""
    ann = _annual_factor(freq)
    common = portfolio_returns.index.intersection(benchmark_returns.index)
    if len(common) < 10:
        return {"alpha": 0.0, "beta": 0.0, "information_ratio": 0.0,
                "up_capture": 0.0, "down_capture": 0.0}

    p = portfolio_returns.loc[common]
    b = benchmark_returns.loc[common]

    # Beta
    cov   = np.cov(p, b)
    beta  = float(cov[0, 1] / cov[1, 1]) if cov[1, 1] > 1e-9 else 0.0

    # Alpha (annualised)
    rf_weekly = (1 + rf) ** (1 / ann) - 1
    alpha = float(((p.mean() - rf_weekly) - beta * (b.mean() - rf_weekly)) * ann)

    # Information ratio
    active = p - b
    ir = float(active.mean() / active.std() * np.sqrt(ann)) if active.std() > 1e-9 else 0.0

    # Up / down capture
    up_mask   = b > 0
    down_mask = b < 0

    def _capture(mask: pd.Series) -> float:
        if mask.sum() < 2:
            return 0.0
        return float(p[mask].mean() / b[mask].mean()) if abs(b[mask].mean()) > 1e-9 else 0.0

    return {
        "alpha":            alpha,
        "beta":             beta,
        "information_ratio": ir,
        "up_capture":       _capture(up_mask),
        "down_capture":     _capture(down_mask),
    }


def compute_all_metrics(nav:              pd.Series,
                        trades:           pd.DataFrame,
                        benchmark_returns: Optional[pd.Series] = None,
                        freq:             str = "W",
                        rf:               float = 0.04) -> dict:
    """Full performance report."""
    returns  = compute_returns(nav)
    ann      = _annual_factor(freq)
    ann_ret  = float((1 + returns.mean()) ** ann - 1) if len(returns) else 0.0
    ann_vol  = float(returns.std() * np.sqrt(ann))    if len(returns) else 0.0
    mdd      = max_drawdown(nav)
    var95, cvar95 = var_cvar(returns, 0.95)

    metrics = {
        "annualised_return":  ann_ret,
        "annualised_vol":     ann_vol,
        "sharpe":             sharpe_ratio(returns, freq, rf),
        "sortino":            sortino_ratio(returns, freq, rf),
        "calmar":             calmar_ratio(returns, nav, freq),
        "omega":              omega_ratio(returns),
        "max_drawdown":       mdd,
        "var_95":             var95,
        "cvar_95":            cvar95,
        "win_rate":           win_rate(trades),
        "profit_factor":      profit_factor(trades),
        "total_trades":       int(len(trades[trades["action"] == "CLOSE"])
                                  if "action" in trades.columns else len(trades)),
        "avg_weeks_held":     float(trades.get("weeks_held", pd.Series([0.0])).mean())
                              if "weeks_held" in trades.columns else 0.0,
    }

    if benchmark_returns is not None:
        metrics.update(benchmark_metrics(returns, benchmark_returns, freq, rf))

    return metrics
