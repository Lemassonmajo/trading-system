#!/usr/bin/env python3
"""
Fetch OHLCV from Yahoo Finance (no auth required).

Used as a drop-in alternative to oanda_fetch.py when OANDA credentials
are not available. Data is suitable for regime detection and backtesting;
do NOT use for live execution (spreads and timestamps differ from OANDA).

Yahoo symbols used:
    EUR_USD  → EURUSD=X
    GBP_USD  → GBPUSD=X
    USD_JPY  → JPY=X
    XAU_USD  → GC=F   (Gold futures — close proxy for spot XAU)

Usage:
    python yahoo_fetch.py --pair EUR_USD --interval 15m --limit 500
    python yahoo_fetch.py --pair XAU_USD --interval 15m --limit 500 --output shared/db/historical.duckdb
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import yfinance as yf
except ImportError:
    print("yfinance not installed. Run: pip install yfinance", file=sys.stderr)
    sys.exit(2)

_THIS = Path(__file__).resolve()
_ROOT = _THIS.parents[3]

SYMBOL_MAP: dict[str, str] = {
    "EUR_USD": "EURUSD=X",
    "EURUSD":  "EURUSD=X",
    "GBP_USD": "GBPUSD=X",
    "GBPUSD":  "GBPUSD=X",
    "USD_JPY": "JPY=X",
    "USDJPY":  "JPY=X",
    "XAU_USD": "GC=F",
    "XAUUSD":  "GC=F",
}

INTERVAL_MAP: dict[str, str] = {
    "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1h", "4h": "4h", "1d": "1d",
    "M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m",
    "H1": "1h", "H4": "4h",
}


def _yahoo_symbol(pair: str) -> str:
    key = pair.upper()
    if key not in SYMBOL_MAP:
        raise ValueError(
            f"Unknown pair '{pair}'. Known: {', '.join(SYMBOL_MAP)}"
        )
    return SYMBOL_MAP[key]


def _yf_interval(interval: str) -> str:
    iv = INTERVAL_MAP.get(interval) or INTERVAL_MAP.get(interval.upper())
    if not iv:
        raise ValueError(f"Unsupported interval '{interval}'. Use: 15m, 1h, 1d, etc.")
    return iv


def fetch_candles(pair: str, interval: str, limit: int) -> list[dict]:
    symbol = _yahoo_symbol(pair)
    yf_iv = _yf_interval(interval)

    # Yahoo Finance intraday data: max 60 days for 1m, max history varies by interval
    # For 15m we typically get ~60 days. Request more and slice to limit.
    period = "60d" if yf_iv in ("1m", "5m", "15m", "30m") else "1y"

    ticker = yf.Ticker(symbol)
    df = ticker.history(period=period, interval=yf_iv, auto_adjust=True)

    if df.empty:
        raise RuntimeError(f"No data returned from Yahoo for {symbol} ({yf_iv})")

    df = df.tail(limit)
    df.index = df.index.tz_convert("UTC")

    candles = []
    for ts, row in df.iterrows():
        candles.append({
            "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "o": round(float(row["Open"]),  6),
            "h": round(float(row["High"]),  6),
            "l": round(float(row["Low"]),   6),
            "c": round(float(row["Close"]), 6),
            "v": round(float(row.get("Volume", 0)), 2),
        })
    return candles


def write_to_duckdb(candles: list[dict], pair: str, interval: str, db_path: Path) -> int:
    try:
        import duckdb
    except ImportError:
        print("duckdb not installed. Run: pip install duckdb", file=sys.stderr)
        sys.exit(2)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute("""
        CREATE TABLE IF NOT EXISTS ohlcv (
            pair       VARCHAR NOT NULL,
            source     VARCHAR NOT NULL,
            interval   VARCHAR NOT NULL,
            ts         TIMESTAMP NOT NULL,
            o          DOUBLE NOT NULL,
            h          DOUBLE NOT NULL,
            l          DOUBLE NOT NULL,
            c          DOUBLE NOT NULL,
            v          DOUBLE NOT NULL,
            fetched_at TIMESTAMP NOT NULL,
            PRIMARY KEY (pair, interval, ts)
        )
    """)
    rows = 0
    for c in candles:
        con.execute("""
            INSERT OR REPLACE INTO ohlcv VALUES (?, 'yahoo', ?, ?, ?, ?, ?, ?, ?, ?)
        """, (pair, interval, c["ts"], c["o"], c["h"], c["l"], c["c"], c["v"], now))
        rows += 1
    con.close()
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pair", required=True,
                    help="e.g. EUR_USD, XAU_USD, GBP_USD, USD_JPY")
    ap.add_argument("--interval", default="15m",
                    help="Candle interval: 15m, 1h, 1d (default: 15m)")
    ap.add_argument("--limit", type=int, default=500,
                    help="Number of candles to return (default: 500)")
    ap.add_argument("--output", default=None,
                    help="Path to DuckDB file. If omitted, prints JSON to stdout.")
    args = ap.parse_args()

    try:
        candles = fetch_candles(args.pair, args.interval, args.limit)
    except Exception as e:
        print(json.dumps({"error": type(e).__name__, "detail": str(e)}), file=sys.stderr)
        sys.exit(1)

    if args.output:
        rows = write_to_duckdb(candles, args.pair, args.interval, Path(args.output))
        print(json.dumps({
            "pair": args.pair,
            "source": "yahoo",
            "interval": args.interval,
            "rows_written": rows,
            "first_ts": candles[0]["ts"] if candles else None,
            "last_ts":  candles[-1]["ts"] if candles else None,
        }))
        print(f"[yahoo] wrote {rows} candles to {args.output}", file=sys.stderr)
    else:
        print(json.dumps(candles, indent=2))


if __name__ == "__main__":
    main()
