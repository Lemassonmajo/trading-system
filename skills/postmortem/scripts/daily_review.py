#!/usr/bin/env python3
"""
Daily review — TO BE IMPLEMENTED IN PHASE 3.

Pattern:
    1. Query journal for today's trades (closed + still open)
    2. Compute daily P&L, R, win rate
    3. Render Markdown report (output to stdout or --output FILE)
    4. Also emit JSON to journal-readable shape
"""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="YYYY-MM-DD; default today UTC")
    ap.add_argument("--output", default=None, help="markdown file path")
    args = ap.parse_args()
    print(json.dumps({
        "status": "not_implemented",
        "phase": 3,
    }, indent=2), file=sys.stderr)
    sys.exit(78)


if __name__ == "__main__":
    main()
