#!/usr/bin/env python3
"""
Fetch candles from OANDA (forex + XAU). Requires OANDA_API_KEY and OANDA_ACCOUNT_ID in env.
Uses practice endpoint by default. Set OANDA_ENV=live for live (NOT recommended yet).

Usage:
    python oanda_fetch.py --pair EUR_USD --granularity M15 --count 500
    python oanda_fetch.py --pair XAU_USD --granularity M15 --count 500 --output shared/db/historical.duckdb
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# OANDA endpoints
PRACTICE_API = "https://api-fxpractice.oanda.com/v3"
LIVE_API = "https://api-fxtrade.oanda.com/v3"

VALID_GRANULARITY = {"M1", "M5", "M15", "M30", "H1", "H4", "D"}


def normalize_pair(pair: str) -> str:
    """Accept EUR/USD, EUR-USD, EURUSD, EUR_USD — return EUR_USD (OANDA format)."""
    p = pair.replace("/", "_").replace("-", "_").upper()
    if "_" not in p and len(p) == 6:
        p = f"{p[:3]}_{p[3:]}"
    return p


def get_env_or_die(key: str) -> str:
    val = os.environ.get(key)
    if not val:
        print(f"[oanda] missing env var: {key}. See .env.example", file=sys.stderr)
        sys.exit(2)
    return val


def fetch_candles(pair: str, granularity: str, count: int = 500) -> list[dict]:
    """Fetch candles from OANDA. Returns canonical candle dicts."""
    if granularity not in VALID_GRANULARITY:
        raise ValueError(f"granularity must be one of {VALID_GRANULARITY}, got {granularity}")

    api_key = get_env_or_die("OANDA_API_KEY")
    env = os.environ.get("OANDA_ENV", "practice").lower()
    base = PRACTICE_API if env == "practice" else LIVE_API

    url = f"{base}/instruments/{pair}/candles"
    params = {"granularity": granularity, "count": min(count, 5000), "price": "M"}  # M = midpoint
    headers = {"Authorization": f"Bearer {api_key}", "Accept-Datetime-Format": "RFC3339"}

    for attempt in range(3):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=15)
            if r.status_code == 429:
                wait = 2 ** attempt
                print(f"[oanda] rate limited, waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            r.raise_for_status()
            break
        except requests.RequestException as e:
            if attempt == 2:
                print(f"[oanda] fetch failed: {e}", file=sys.stderr)
                sys.exit(2)
            time.sleep(2 ** attempt)

    data = r.json()
    candles = []
    for k in data.get("candles", []):
        if not k.get("complete", False):
            # skip the still-forming candle to avoid stale data downstream
            continue
        mid = k["mid"]
        candles.append({
            "ts": k["time"],
            "o": float(mid["o"]),
            "h": float(mid["h"]),
            "l": float(mid["l"]),
            "c": float(mid["c"]),
            "v": float(k.get("volume", 0)),
        })
    return candles


def write_to_duckdb(candles: list[dict], pair: str, granularity: str, db_path: Path) -> int:
    """Upsert candles into DuckDB. Maps OANDA granularity to our interval naming."""
    try:
        import duckdb
    except ImportError:
        print("[oanda] duckdb not installed. pip install duckdb", file=sys.stderr)
        sys.exit(2)

    granularity_map = {"M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m",
                       "H1": "1h", "H4": "4h", "D": "1d"}
    interval = granularity_map.get(granularity, granularity)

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
    rows = [(pair, "oanda", interval, c["ts"], c["o"], c["h"], c["l"], c["c"], c["v"], fetched_at)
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
    ap.add_argument("--pair", required=True, help="e.g. EUR_USD, EUR/USD, XAU_USD")
    ap.add_argument("--granularity", default="M15", choices=sorted(VALID_GRANULARITY))
    ap.add_argument("--count", type=int, default=500, help="max 5000")
    ap.add_argument("--output", type=str, default=None, help="duckdb path; omit for stdout JSON")
    args = ap.parse_args()

    pair = normalize_pair(args.pair)
    candles = fetch_candles(pair, args.granularity, args.count)

    if args.output:
        rows = write_to_duckdb(candles, pair, args.granularity, Path(args.output))
        print(f"[oanda] wrote {rows} candles to {args.output}", file=sys.stderr)
        print(json.dumps({
            "pair": pair, "source": "oanda", "granularity": args.granularity,
            "rows_written": rows, "first_ts": candles[0]["ts"] if candles else None,
            "last_ts": candles[-1]["ts"] if candles else None,
        }))
    else:
        print(json.dumps({
            "pair": pair, "source": "oanda", "granularity": args.granularity,
            "candles": candles,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }, indent=2))


if __name__ == "__main__":
    main()
