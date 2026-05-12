#!/usr/bin/env python3
"""
Fetch crypto sentiment indicators:
- Fear & Greed Index from alternative.me (no auth)
- Binance funding rates and open interest

Usage:
    python sentiment_fetch.py --indicator fear_greed
    python sentiment_fetch.py --indicator funding --pair BTCUSDT
"""
import argparse
import json
import sys
from datetime import datetime, timezone

import requests

FEAR_GREED_API = "https://api.alternative.me/fng/"
BINANCE_FUTURES_FUNDING = "https://fapi.binance.com/fapi/v1/fundingRate"
BINANCE_FUTURES_OI = "https://fapi.binance.com/fapi/v1/openInterest"


def fetch_fear_greed(limit: int = 30) -> dict:
    """Fetch the last N days of Fear & Greed Index."""
    try:
        r = requests.get(FEAR_GREED_API, params={"limit": limit}, timeout=10)
        r.raise_for_status()
        data = r.json()
        return {
            "indicator": "fear_greed",
            "source": "alternative.me",
            "values": [
                {"ts": datetime.fromtimestamp(int(d["timestamp"]), tz=timezone.utc).isoformat(),
                 "value": int(d["value"]),
                 "classification": d["value_classification"]}
                for d in data.get("data", [])
            ],
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
    except requests.RequestException as e:
        print(f"[sentiment] fear_greed fetch failed: {e}", file=sys.stderr)
        sys.exit(2)


def fetch_funding(pair: str, limit: int = 100) -> dict:
    """Fetch funding rates for a perpetual pair from Binance Futures."""
    try:
        r = requests.get(BINANCE_FUTURES_FUNDING,
                         params={"symbol": pair, "limit": limit}, timeout=10)
        r.raise_for_status()
        data = r.json()
        return {
            "indicator": "funding_rate",
            "pair": pair,
            "source": "binance_futures",
            "values": [
                {"ts": datetime.fromtimestamp(d["fundingTime"] / 1000, tz=timezone.utc).isoformat(),
                 "rate": float(d["fundingRate"])}
                for d in data
            ],
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
    except requests.RequestException as e:
        print(f"[sentiment] funding fetch failed: {e}", file=sys.stderr)
        sys.exit(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--indicator", required=True, choices=["fear_greed", "funding"])
    ap.add_argument("--pair", default="BTCUSDT", help="for funding only")
    ap.add_argument("--limit", type=int, default=30)
    args = ap.parse_args()

    if args.indicator == "fear_greed":
        result = fetch_fear_greed(args.limit)
    else:
        result = fetch_funding(args.pair, args.limit)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
