#!/usr/bin/env python3
"""
Orchestrator — TO BE IMPLEMENTED IN PHASE 2.

Reads pairs.yaml, runs the full pipeline per pair. See SKILL.md for the order.
"""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default=None, help="single pair; omit for all configured")
    ap.add_argument("--paper", default="true", choices=["true", "false"])
    args = ap.parse_args()
    print(json.dumps({
        "status": "not_implemented",
        "phase": 2,
        "next_step": "implement pipeline per SKILL.md, in this exact order",
    }, indent=2), file=sys.stderr)
    sys.exit(78)


if __name__ == "__main__":
    main()
