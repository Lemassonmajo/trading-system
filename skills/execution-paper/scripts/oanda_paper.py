#!/usr/bin/env python3
"""
OANDA practice paper executor — TO BE IMPLEMENTED IN PHASE 2.

Suggested dependency: oandapyV20
    pip install oandapyV20

Endpoint: https://api-fxpractice.oanda.com/v3

Pattern:
    1. Read sized signal from --signal-file
    2. Authenticate with OANDA_API_KEY and OANDA_ACCOUNT_ID
    3. Place MarketOrder (or LimitOrder) with attached StopLossOnFill and TakeProfitOnFill
    4. Confirm trade open via /trades endpoint
    5. Update journal
    6. Return JSON per SKILL.md format
"""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--signal-file", required=True)
    args = ap.parse_args()
    print(json.dumps({
        "status": "not_implemented",
        "phase": 2,
        "next_step": "wire up oandapyV20 against practice, emit JSON per SKILL.md",
    }, indent=2), file=sys.stderr)
    sys.exit(78)


if __name__ == "__main__":
    main()
