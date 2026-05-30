# 🌾 WHEAT-QUANT

**Institutional-grade alternative-data quantitative trading system for WEAT ETF (Teucrium Wheat Fund).**

WHEAT-QUANT fuses four alternative data signals — Sentinel-2 satellite NDVI crop-stress (35%), NOAA drought-monitor + Open-Meteo weather (30%), CFTC Commitment of Traders positioning (25%), and Google Trends import-demand from five key importing nations (10%) — into a single weekly composite score that drives LONG / SHORT / NEUTRAL position decisions on WEAT ETF. Anti-lookahead bias is enforced per-signal at the data-loading layer (COT T−1 day, NDVI T−7 days, Trends T−3 days), with all fills executing at next-bar open. A dual-confirmation hysteresis filter (2 consecutive weekly readings required) and a ±0.05 threshold band prevent whipsaw, while volatility-targeting (12% annual) blended with quarter-Kelly sizing scales positions dynamically; drawdown scalars automatically cut to 50% at >8% DD, 25% at >12%, and halt trading entirely above 15%. The full system runs on a `schedule`-based ET-timezone daemon, persists state in DuckDB, supports live execution via Tastytrade (Alpaca fallback), and ships with a 5-page Streamlit monitoring dashboard, walk-forward backtester (26-week IS / 26-week OOS), and an interactive Next.js showcase site deployable to Vercel.

## Quick Start

```bash
pip install -r requirements.txt
cp .env.example .env          # fill in API keys
python scripts/validate_data.py
python scripts/run_backtest.py --start 2019-01-01 --end 2024-01-01 --plot
python scripts/run_live.py --broker paper --dry-run
```

## Structure

```
wheat_quant/
├── config/          # settings.yaml, regions.yaml
├── data/            # ingestion + DuckDB feature store
├── signals/         # NDVI, weather, COT, trends, composite
├── backtest/        # engine, metrics, tearsheet, walk-forward
├── risk/            # position sizer, monitor, circuit breaker
├── execution/       # paper, tastytrade, alpaca brokers
├── scheduler/       # pipeline daemon (ET cron)
├── monitoring/      # Streamlit dashboard + email alerts
├── tests/           # 48-test suite
├── website/         # Interactive Next.js Vercel site
└── scripts/         # CLI entry points
```

## Backtest Targets
| Metric | Target |
|--------|--------|
| Sharpe Ratio | > 1.20 |
| Max Drawdown | < 25% |
| Win Rate | > 52% |
| Trades (5Y) | 40+ |
