#!/usr/bin/env python3
"""
Vectorbt-based backtest runner — TO BE IMPLEMENTED IN PHASE 1.

Plan:
    1. Load OHLCV from DuckDB for --pair --interval and date range
    2. For each candle close, compute regime + signal using the SAME code path as live
       (the analyst's analyze.py function should be importable, not duplicated here)
    3. For approved signals, simulate entry on next candle open with configured slippage
    4. Track exits: stop, target_1R partial, runner trail via chandelier
    5. Build trade log and compute KPIs per SKILL.md output format
    6. Write CSV log + JSON summary

Key:
    - No lookahead
    - Same risk.yaml as live
    - Import analyst as a Python module — do NOT shell out per-candle
"""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", required=True)
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--from", dest="date_from", required=True)
    ap.add_argument("--to", dest="date_to", required=True)
    ap.add_argument("--setup", default="breakout")
    args = ap.parse_args()
    print(json.dumps({
        "status": "not_implemented",
        "phase": 1,
        "next_step": "implement backtest engine reusing analyst code path",
    }, indent=2), file=sys.stderr)
    sys.exit(78)


if __name__ == "__main__":
    main()
