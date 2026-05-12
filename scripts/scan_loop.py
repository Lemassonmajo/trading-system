#!/usr/bin/env python3
"""
Scan loop — runs the full pipeline (fetch → regime → analyze) every 15 minutes.

Logs each run to shared/logs/scan_YYYYMMDD.log and prints a compact summary
to stdout. Runs indefinitely until interrupted with Ctrl+C.

Usage:
    python scripts/scan_loop.py
    python scripts/scan_loop.py --interval-minutes 15
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Force UTF-8 output so Windows cmd.exe doesn't break on non-ASCII chars
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "shared" / "logs"
RUN_PY = ROOT / "run.py"

INTERVAL_MINUTES = 15


def _load_run() -> object:
    spec = importlib.util.spec_from_file_location("run", RUN_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _log(msg: str, log_file: Path):
    line = f"[{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}] {msg}"
    print(line, flush=True)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_scan(log_file: Path) -> list[dict]:
    import argparse
    run = _load_run()
    args = argparse.Namespace(interval="15m", limit=500, func=run.cmd_scan)

    import io, contextlib
    buf = io.StringIO()
    # cmd_scan prints to stdout; capture it so we can log it cleanly
    with contextlib.redirect_stdout(buf):
        results = run.cmd_scan(args)

    output = buf.getvalue()
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(output)

    return results or []


def summarize(results: list[dict]) -> str:
    parts = []
    for r in results:
        sig = r.get("signal", "none")
        pair = r.get("pair", "?")
        regime = r.get("regime", "?")
        if sig != "none":
            lvl = r.get("levels", {}) or {}
            parts.append(
                f"  *** SIGNAL {pair}: {sig.upper()} | {regime} | "
                f"entry={lvl.get('entry')} stop={lvl.get('stop')} "
                f"confidence={r.get('confidence')}"
            )
        else:
            parts.append(f"  {pair}: no signal | {regime}")
    return "\n".join(parts)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval-minutes", type=int, default=INTERVAL_MINUTES)
    args = ap.parse_args()
    interval_sec = args.interval_minutes * 60

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Scan loop started — running every {args.interval_minutes} min. Ctrl+C to stop.", flush=True)
    print(f"Logs -> {LOG_DIR}", flush=True)

    while True:
        now = datetime.now(timezone.utc)
        log_file = LOG_DIR / f"scan_{now.strftime('%Y%m%d')}.log"

        _log(f"=== SCAN START ===", log_file)
        try:
            results = run_scan(log_file)
            summary = summarize(results)
            _log(f"RESULTS:\n{summary}", log_file)

            signals = [r for r in results if r.get("signal") != "none"]
            if signals:
                _log(f"*** {len(signals)} SIGNAL(S) FOUND — check journal ***", log_file)
            else:
                _log("No signals this cycle.", log_file)

        except Exception as e:
            _log(f"ERROR during scan: {e}", log_file)

        _log(f"Next scan in {args.interval_minutes} min.", log_file)
        print(f"\nSleeping {args.interval_minutes} min...\n", flush=True)
        time.sleep(interval_sec)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nScan loop stopped.", flush=True)
