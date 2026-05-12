#!/usr/bin/env python3
"""
Fetch macro indicators from FRED (Federal Reserve Economic Data).
Free API key at https://fred.stlouisfed.org/docs/api/api_key.html

Indicators relevant to crypto+forex day trading:
- DGS10: US 10Y yield
- DGS2:  US 2Y yield
- DTWEXBGS: USD Index (DXY proxy)
- VIXCLS: VIX

Usage:
    python macro_fetch.py --series DTWEXBGS --limit 30
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

import requests

FRED_API = "https://api.stlouisfed.org/fred/series/observations"

KNOWN_SERIES = {
    "DGS10": "US 10Y Treasury yield",
    "DGS2": "US 2Y Treasury yield",
    "DTWEXBGS": "USD broad index (DXY proxy)",
    "VIXCLS": "VIX (CBOE Volatility Index)",
    "T10Y2Y": "10Y minus 2Y spread (recession signal)",
}


def fetch_series(series: str, limit: int = 30) -> dict:
    api_key = os.environ.get("FRED_API_KEY")
    if not api_key:
        print("[fred] missing FRED_API_KEY. Get one free at fred.stlouisfed.org", file=sys.stderr)
        sys.exit(2)

    try:
        r = requests.get(FRED_API, params={
            "series_id": series,
            "api_key": api_key,
            "file_type": "json",
            "limit": limit,
            "sort_order": "desc",
        }, timeout=15)
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        print(f"[fred] fetch failed: {e}", file=sys.stderr)
        sys.exit(2)

    obs = data.get("observations", [])
    return {
        "series": series,
        "description": KNOWN_SERIES.get(series, ""),
        "source": "fred",
        "values": [{"date": o["date"], "value": float(o["value"]) if o["value"] != "." else None}
                   for o in obs],
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", required=True, help=f"FRED series id. Common: {list(KNOWN_SERIES)}")
    ap.add_argument("--limit", type=int, default=30)
    args = ap.parse_args()

    result = fetch_series(args.series, args.limit)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
