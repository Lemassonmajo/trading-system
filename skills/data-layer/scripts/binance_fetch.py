#!/usr/bin/env python3
"""
Fetch OHLCV from Binance public API. No auth required for market data.

Usage:
    python binance_fetch.py --pair BTCUSDT --interval 15m --limit 500
    python binance_fetch.py --pair BTCUSDT --interval 15m --limit 500 --output shared/db/historical.duckdb
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

BINANCE_API = "https://api.binance.com/api/v3/klines"
VALID_INTERVALS = {"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "1d"}


def normalize_pair(pair: str) -> str:
    """Accept BTC/USDT, BTC-USDT, BTCUSDT — return BTCUSDT."""
    return pair.replace("/", "").replace("-", "").upper()


def fetch_klines(pair: str, interval: str, limit: int = 500, start_ms: int | None = None) -> list[dict]:
    """Fetch klines from Binance. Returns canonical candle dicts."""
    if interval not in VALID_INTERVALS:
        raise ValueError(f"interval must be one of {VALID_INTERVALS}, got {interval}")

    params = {"symbol": pair, "interval": interval, "limit": min(limit, 1000)}
    if start_ms:
        params["startTime"] = start_ms

    for attempt in range(3):
        try:
            r = requests.get(BINANCE_API, params=params, timeout=10)
            if r.status_code == 429:
                wait = 2 ** attempt
                print(f"[binance] rate limited, waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            r.raise_for_status()
            break
        except requests.RequestException as e:
            if attempt == 2:
                print(f"[binance] fetch failed: {e}", file=sys.stderr)
                sys.exit(2)
            time.sleep(2 ** attempt)

    raw = r.json()
    candles = []
    for k in raw:
        candles.append({
            "ts": datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc).isoformat(),
            "o": float(k[1]),
            "h": float(k[2]),
            "l": float(k[3]),
            "c": float(k[4]),
            "v": float(k[5]),
        })
    return candles


def write_to_duckdb(candles: list[dict], pair: str, interval: str, db_path: Path) -> int:
    """Upsert candles into DuckDB. Returns rows written."""
    try:
        import duckdb
    except ImportError:
        print("[binance] duckdb not installed. pip install duckdb", file=sys.stderr)
        sys.exit(2)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    conn.execute("""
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
    fetched_at = datetime.now(timezone.utc).isoformat()
    rows = [(pair, "binance", interval, c["ts"], c["o"], c["h"], c["l"], c["c"], c["v"], fetched_at)
            for c in candles]
    conn.executemany("""
        INSERT INTO ohlcv VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (pair, interval, ts) DO UPDATE SET
            o = excluded.o, h = excluded.h, l = excluded.l,
            c = excluded.c, v = excluded.v, fetched_at = excluded.fetched_at
    """, rows)
    conn.close()
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", required=True, help="e.g. BTCUSDT or BTC/USDT")
    ap.add_argument("--interval", default="15m", help="1m,5m,15m,30m,1h,4h,1d")
    ap.add_argument("--limit", type=int, default=500, help="max 1000")
    ap.add_argument("--output", type=str, default=None, help="duckdb path; omit for stdout JSON")
    args = ap.parse_args()

    pair = normalize_pair(args.pair)
    candles = fetch_klines(pair, args.interval, args.limit)

    if args.output:
        rows = write_to_duckdb(candles, pair, args.interval, Path(args.output))
        print(f"[binance] wrote {rows} candles to {args.output}", file=sys.stderr)
        print(json.dumps({
            "pair": pair, "source": "binance", "interval": args.interval,
            "rows_written": rows, "first_ts": candles[0]["ts"] if candles else None,
            "last_ts": candles[-1]["ts"] if candles else None,
        }))
    else:
        print(json.dumps({
            "pair": pair, "source": "binance", "interval": args.interval,
            "candles": candles,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }, indent=2))


if __name__ == "__main__":
    main()
