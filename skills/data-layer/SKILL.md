---
name: data-layer
description: Fetch market data for crypto and forex day trading. Use whenever the user needs current or historical OHLCV (open/high/low/close/volume) for BTC, ETH, SOL on Binance, or for EUR/USD, GBP/USD, USD/JPY, XAU/USD on OANDA. Also use for macro context (US yields, DXY, VIX via FRED) and crypto sentiment (Fear & Greed Index). Always invoke this skill before any analyst skill — analysts never fetch their own data.
---

# Data Layer

Single source of truth for market data fetching. Every other skill in this system receives data from here.

## When to use

Invoke this skill whenever:
- The user asks for current price, latest candles, or historical data for any supported pair
- Another skill (regime-detector, breakout-analyst, backtest) needs OHLCV data
- The user asks about macro context, DXY, US yields, VIX
- The user asks about crypto sentiment

## Supported pairs

- **Crypto (Binance)**: BTC/USDT, ETH/USDT, SOL/USDT
- **Forex/Commodity (OANDA)**: EUR/USD, GBP/USD, USD/JPY, XAU/USD

Default timeframe: **15m** (intraday standard, see `shared/config/pairs.yaml`).

## Scripts

### `scripts/binance_fetch.py`

Fetch OHLCV from Binance public API (no auth needed for market data) or Binance testnet (for paper trading account state).

```bash
python skills/data-layer/scripts/binance_fetch.py \
  --pair BTCUSDT \
  --interval 15m \
  --limit 500 \
  --output shared/db/historical.duckdb
```

Returns JSON to stdout when `--output` is omitted; writes to DuckDB otherwise.

### `scripts/oanda_fetch.py`

Fetch candles from OANDA (forex + XAU). Requires `OANDA_API_KEY` and `OANDA_ACCOUNT_ID` in `.env`. Uses practice endpoint by default.

```bash
python skills/data-layer/scripts/oanda_fetch.py \
  --pair EUR_USD \
  --granularity M15 \
  --count 500 \
  --output shared/db/historical.duckdb
```

Note: OANDA uses `EUR_USD` (underscore) not `EUR/USD`. The script accepts both.

### `scripts/macro_fetch.py`

Fetch macro indicators from FRED (US yields, DXY, VIX). Requires `FRED_API_KEY` in `.env`.

### `scripts/sentiment_fetch.py`

Fetch crypto Fear & Greed Index from alternative.me (no auth needed) and Binance funding rates / open interest.

## Output format

All fetch scripts return data in a canonical shape:

```json
{
  "pair": "BTC/USDT",
  "source": "binance",
  "interval": "15m",
  "candles": [
    {"ts": "2026-05-11T08:00:00Z", "o": 64321.0, "h": 64580.5, "l": 64210.0, "c": 64510.2, "v": 1234.5}
  ],
  "fetched_at": "2026-05-11T09:02:11Z"
}
```

When `--output` writes to DuckDB, the table is `ohlcv(pair, source, interval, ts, o, h, l, c, v, fetched_at)` with primary key `(pair, interval, ts)`. Upserts are idempotent — running the same fetch twice does not duplicate rows.

## Rate limits and caching

- Binance public API: 1200 req/min per IP. The scripts include a basic backoff.
- OANDA practice: 120 req/min per account. The scripts respect this.
- Always prefer DuckDB cache over re-fetching: scripts check `historical.duckdb` and only fetch the missing window.

## When data is unavailable

If an API is down or credentials missing, the script exits with code 2 and a clear message on stderr. Never silently return fake data — downstream analysts assume the data is real.
