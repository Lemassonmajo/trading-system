#!/usr/bin/env python3
"""
Binance testnet paper executor — TO BE IMPLEMENTED IN PHASE 2.

Suggested dependency: python-binance
    pip install python-binance

Endpoints:
    spot:     https://testnet.binance.vision/api
    futures:  https://testnet.binancefuture.com/fapi

Pattern:
    1. Read sized signal from --signal-file (JSON output of risk-manager)
    2. Authenticate with BINANCE_TESTNET_API_KEY / BINANCE_TESTNET_SECRET
    3. Place entry order (limit at retest by default)
    4. On fill, place stop-market + take-profit-limit (OCO if spot)
    5. Update journal: status -> entered, with fill price and order ids
    6. Return JSON per SKILL.md format
"""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--signal-file", required=True)
    ap.add_argument("--market", default="spot", choices=["spot", "futures"])
    args = ap.parse_args()
    print(json.dumps({
        "status": "not_implemented",
        "phase": 2,
        "next_step": "wire up python-binance against testnet, emit JSON per SKILL.md",
    }, indent=2), file=sys.stderr)
    sys.exit(78)


if __name__ == "__main__":
    main()
