"""
prices.py — WEAT ETF and related instrument price ingestion via yfinance.

Fetches OHLCV and computes: SMAs, RSI, Bollinger Bands, realized volatility.
Stores to prices_daily via upsert (idempotent).
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import yfinance as yf
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

import duckdb

TICKERS = ["WEAT", "ZW=F", "UUP", "GLD", "SPY"]


# ── Technical indicators ─────────────────────────────────────────────────────

def _compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _compute_bollinger(series: pd.Series, window: int = 20,
                       num_std: float = 2.0) -> tuple[pd.Series, pd.Series, pd.Series]:
    mid = series.rolling(window).mean()
    std = series.rolling(window).std()
    return mid + num_std * std, mid, mid - num_std * std


def _add_technicals(df: pd.DataFrame) -> pd.DataFrame:
    c = df["close"]
    df["sma_10"]  = c.rolling(10).mean()
    df["sma_20"]  = c.rolling(20).mean()
    df["sma_50"]  = c.rolling(50).mean()
    df["sma_200"] = c.rolling(200).mean()
    df["rsi_14"]  = _compute_rsi(c)
    df["bb_upper"], df["bb_middle"], df["bb_lower"] = _compute_bollinger(c)
    log_ret = np.log(c / c.shift(1))
    df["realized_vol_20d"] = log_ret.rolling(20).std() * np.sqrt(252)
    return df


# ── Fetch ─────────────────────────────────────────────────────────────────────

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=30))
def fetch_price_data(ticker: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Download OHLCV + technicals for one ticker."""
    logger.bind(module="prices", ticker=ticker).info(
        f"Fetching {start.date()} → {end.date()}")

    raw = yf.download(
        ticker,
        start=start.strftime("%Y-%m-%d"),
        end=(end + timedelta(days=1)).strftime("%Y-%m-%d"),
        auto_adjust=True, progress=False,
    )
    if raw.empty:
        raise ValueError(f"No data returned for {ticker}")

    # Flatten MultiIndex columns yfinance sometimes returns
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = [col[0].lower() for col in raw.columns]
    else:
        raw.columns = [c.lower() for c in raw.columns]

    raw = raw.reset_index()
    raw = raw.rename(columns={"Date": "date", "index": "date"})
    raw["date"]   = pd.to_datetime(raw["date"]).dt.date
    raw["ticker"] = ticker
    raw = raw.sort_values("date").reset_index(drop=True)

    for col in ["open", "high", "low", "close", "volume"]:
        if col not in raw.columns:
            raw[col] = np.nan

    raw = _add_technicals(raw)
    cols = ["date","ticker","open","high","low","close","volume",
            "sma_10","sma_20","sma_50","sma_200","rsi_14",
            "bb_upper","bb_middle","bb_lower","realized_vol_20d"]
    return raw[[c for c in cols if c in raw.columns]]


def upsert_prices(conn: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    conn.register("_price_stg", df)
    conn.execute("""
        INSERT OR REPLACE INTO prices_daily
        SELECT date,ticker,open,high,low,close,volume,
               sma_10,sma_20,sma_50,sma_200,rsi_14,
               bb_upper,bb_middle,bb_lower,realized_vol_20d,
               current_timestamp,'yfinance'
        FROM _price_stg
    """)
    conn.unregister("_price_stg")
    return len(df)


def ingest_all_prices(conn: duckdb.DuckDBPyConnection,
                      start: datetime, end: datetime,
                      tickers: list[str] | None = None) -> dict[str, int]:
    results = {}
    for ticker in tickers or TICKERS:
        try:
            df   = fetch_price_data(ticker, start, end)
            rows = upsert_prices(conn, df)
            results[ticker] = rows
            logger.bind(module="prices", ticker=ticker).info(f"Upserted {rows} rows")
        except Exception as exc:
            logger.bind(module="prices", ticker=ticker).error(f"Failed: {exc}")
            results[ticker] = 0
        time.sleep(0.5)
    return results


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def get_current_price(ticker: str) -> float:
    hist = yf.Ticker(ticker).history(period="2d")
    if hist.empty:
        raise ValueError(f"Cannot fetch price for {ticker}")
    return float(hist["Close"].iloc[-1])


def get_futures_curve_slope() -> float:
    """Return contango(+) or backwardation(-) in basis points."""
    try:
        fp  = float(yf.Ticker("ZW=F").history(period="2d")["Close"].iloc[-1])
        np_ = float(yf.Ticker("ZWK25.CBT").history(period="2d")["Close"].iloc[-1])
        return (np_ - fp) / fp * 10_000
    except Exception as exc:
        logger.warning(f"Futures curve slope failed: {exc}")
        return 0.0
