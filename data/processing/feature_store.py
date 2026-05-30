"""
feature_store.py — Central DuckDB database.

All ingestion modules write here; all signal modules read from here.
Schema is defined once, enforced idempotently on every connection open.
"""
from __future__ import annotations

import os
from pathlib import Path

import duckdb
from loguru import logger

_CONN: duckdb.DuckDBPyConnection | None = None
_DB_PATH: str | None = None


def get_db_path() -> str:
    return os.environ.get("DB_PATH", "data/wheat_quant.duckdb")


def get_connection(db_path: str | None = None, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    global _CONN, _DB_PATH
    path = db_path or get_db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if _CONN is not None and path == _DB_PATH and not read_only:
        return _CONN
    conn = duckdb.connect(path, read_only=read_only)
    _apply_schema(conn)
    if not read_only:
        _CONN = conn
        _DB_PATH = path
    logger.debug(f"DuckDB opened: {path}")
    return conn


def _apply_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Create all tables if they don't exist. Fully idempotent."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ndvi_weekly (
            date DATE NOT NULL,
            region VARCHAR NOT NULL,
            mean_ndvi FLOAT,
            median_ndvi FLOAT,
            pct_stressed FLOAT,
            cloud_cover_pct FLOAT,
            yoy_ndvi_change FLOAT,
            rolling_4wk_change FLOAT,
            ingested_at TIMESTAMP DEFAULT current_timestamp,
            data_source VARCHAR DEFAULT 'sentinel_hub',
            PRIMARY KEY (date, region)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS weather_weekly (
            date DATE NOT NULL,
            region VARCHAR NOT NULL,
            precip_30d_mm FLOAT,
            temp_avg_c FLOAT,
            et_30d_mm FLOAT,
            spei_proxy FLOAT,
            drought_d2_plus_pct FLOAT,
            heading_stage_stress BOOLEAN,
            ingested_at TIMESTAMP DEFAULT current_timestamp,
            data_source VARCHAR DEFAULT 'open_meteo',
            PRIMARY KEY (date, region)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cot_weekly (
            report_date DATE PRIMARY KEY,
            commercial_net INTEGER,
            spec_net INTEGER,
            open_interest INTEGER,
            commercial_net_zscore FLOAT,
            spec_net_zscore FLOAT,
            oi_pct_change FLOAT,
            extreme_spec_long BOOLEAN,
            commercial_bullish BOOLEAN,
            ingested_at TIMESTAMP DEFAULT current_timestamp,
            data_source VARCHAR DEFAULT 'cftc'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trends_weekly (
            date DATE PRIMARY KEY,
            importer_stress_index FLOAT,
            exporter_concern_index FLOAT,
            egypt_score FLOAT,
            turkey_score FLOAT,
            indonesia_score FLOAT,
            nigeria_score FLOAT,
            philippines_score FLOAT,
            ingested_at TIMESTAMP DEFAULT current_timestamp,
            data_source VARCHAR DEFAULT 'google_trends'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS prices_daily (
            date DATE NOT NULL,
            ticker VARCHAR NOT NULL,
            open FLOAT, high FLOAT, low FLOAT, close FLOAT, volume BIGINT,
            sma_10 FLOAT, sma_20 FLOAT, sma_50 FLOAT, sma_200 FLOAT,
            rsi_14 FLOAT,
            bb_upper FLOAT, bb_middle FLOAT, bb_lower FLOAT,
            realized_vol_20d FLOAT,
            ingested_at TIMESTAMP DEFAULT current_timestamp,
            data_source VARCHAR DEFAULT 'yfinance',
            PRIMARY KEY (date, ticker)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS signal_history (
            date DATE PRIMARY KEY,
            ndvi_signal FLOAT,
            weather_signal FLOAT,
            cot_signal FLOAT,
            trends_signal FLOAT,
            seasonal_signal FLOAT,
            composite_score FLOAT,
            signals_available INTEGER,
            position VARCHAR,
            confidence FLOAT,
            ingested_at TIMESTAMP DEFAULT current_timestamp
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS backtest_trades (
            trade_id VARCHAR PRIMARY KEY,
            entry_date DATE, exit_date DATE,
            direction VARCHAR,
            entry_price FLOAT, exit_price FLOAT,
            shares INTEGER,
            gross_pnl FLOAT, commission FLOAT, slippage FLOAT, net_pnl FLOAT,
            holding_days INTEGER,
            exit_reason VARCHAR,
            entry_composite FLOAT, exit_composite FLOAT,
            ingested_at TIMESTAMP DEFAULT current_timestamp
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS paper_portfolio (
            snapshot_date DATE PRIMARY KEY,
            cash FLOAT, weat_shares INTEGER, weat_price FLOAT,
            portfolio_value FLOAT, open_trade_id VARCHAR,
            peak_value FLOAT, current_drawdown FLOAT,
            ingested_at TIMESTAMP DEFAULT current_timestamp
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS paper_trades (
            trade_id VARCHAR PRIMARY KEY,
            entry_date DATE, exit_date DATE, direction VARCHAR,
            entry_price FLOAT, exit_price FLOAT, shares INTEGER,
            gross_pnl FLOAT, commission FLOAT, slippage FLOAT, net_pnl FLOAT,
            holding_days INTEGER, exit_reason VARCHAR,
            ingested_at TIMESTAMP DEFAULT current_timestamp
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ingestion_log (
            id INTEGER PRIMARY KEY,
            job_name VARCHAR,
            run_at TIMESTAMP DEFAULT current_timestamp,
            status VARCHAR,
            rows_upserted INTEGER,
            error_message VARCHAR
        )
    """)
    conn.execute("CREATE SEQUENCE IF NOT EXISTS ingestion_log_seq START 1")
    logger.debug("Schema applied.")


def log_ingestion(conn, job_name: str, status: str,
                  rows_upserted: int = 0, error_message: str | None = None) -> None:
    conn.execute(
        "INSERT INTO ingestion_log (id,job_name,run_at,status,rows_upserted,error_message) "
        "VALUES (nextval('ingestion_log_seq'),?,current_timestamp,?,?,?)",
        [job_name, status, rows_upserted, error_message],
    )


def close_connection() -> None:
    global _CONN
    if _CONN:
        _CONN.close()
        _CONN = None
