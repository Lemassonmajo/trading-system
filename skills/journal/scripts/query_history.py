#!/usr/bin/env python3
"""
Read-only query interface for the trade journal.

Usage:
    python query_history.py --since 7d                       # last 7 days, all
    python query_history.py --since 30d --pair BTCUSDT       # filter pair
    python query_history.py --since 30d --status closed_win  # filter status
    python query_history.py --metrics --since 30d            # aggregate KPIs
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def parse_since(spec: str) -> str:
    """'7d' -> ISO timestamp 7 days ago. Accepts d, h."""
    m = re.match(r"^(\d+)([dh])$", spec)
    if not m:
        raise ValueError(f"--since must be like '7d' or '24h', got {spec}")
    n, unit = int(m.group(1)), m.group(2)
    delta = timedelta(days=n) if unit == "d" else timedelta(hours=n)
    return (datetime.now(timezone.utc) - delta).isoformat()


def connect(db_path: str) -> sqlite3.Connection:
    p = Path(db_path)
    if not p.exists():
        print(f"[journal] db not found: {db_path}", file=sys.stderr)
        sys.exit(2)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    return conn


def query_trades(conn, since_iso: str, pair: str | None, status: str | None,
                 setup: str | None, limit: int) -> list[dict]:
    where = ["signal_ts >= ?"]
    params = [since_iso]
    if pair:
        where.append("pair = ?"); params.append(pair)
    if status:
        where.append("status = ?"); params.append(status)
    if setup:
        where.append("setup = ?"); params.append(setup)
    sql = f"""SELECT * FROM trades WHERE {' AND '.join(where)}
             ORDER BY signal_ts DESC LIMIT ?"""
    params.append(limit)
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def compute_metrics(conn, since_iso: str) -> dict:
    rows = conn.execute("""
        SELECT status, r_multiple, pnl_pct, setup, pair
        FROM trades
        WHERE signal_ts >= ? AND status IN ('closed_win','closed_loss','closed_be')
    """, (since_iso,)).fetchall()

    if not rows:
        return {"trades": 0, "note": "no closed trades in window"}

    n = len(rows)
    wins   = [r for r in rows if r["status"] == "closed_win"]
    losses = [r for r in rows if r["status"] == "closed_loss"]
    bes    = [r for r in rows if r["status"] == "closed_be"]

    win_rate = len(wins) / n if n else 0
    avg_r    = sum((r["r_multiple"] or 0) for r in rows) / n
    sum_pos  = sum((r["pnl_pct"] or 0) for r in wins)
    sum_neg  = abs(sum((r["pnl_pct"] or 0) for r in losses))
    profit_factor = (sum_pos / sum_neg) if sum_neg > 0 else None
    expectancy = avg_r  # in R units

    by_setup: dict[str, dict] = {}
    for r in rows:
        s = r["setup"]
        by_setup.setdefault(s, {"n": 0, "wins": 0, "sum_r": 0.0})
        by_setup[s]["n"] += 1
        by_setup[s]["wins"] += 1 if r["status"] == "closed_win" else 0
        by_setup[s]["sum_r"] += r["r_multiple"] or 0
    for s, d in by_setup.items():
        d["win_rate"] = round(d["wins"] / d["n"], 3) if d["n"] else None
        d["avg_r"] = round(d["sum_r"] / d["n"], 3) if d["n"] else None

    return {
        "since": since_iso,
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "breakevens": len(bes),
        "win_rate": round(win_rate, 3),
        "avg_r_multiple": round(avg_r, 3),
        "expectancy_R": round(expectancy, 3),
        "profit_factor": round(profit_factor, 3) if profit_factor is not None else None,
        "by_setup": by_setup,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default="shared/db/trades.db")
    ap.add_argument("--since", default="7d")
    ap.add_argument("--pair")
    ap.add_argument("--status")
    ap.add_argument("--setup")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--metrics", action="store_true")
    args = ap.parse_args()

    since_iso = parse_since(args.since)
    conn = connect(args.db_path)
    try:
        if args.metrics:
            result = compute_metrics(conn, since_iso)
        else:
            result = {"trades": query_trades(conn, since_iso, args.pair, args.status,
                                             args.setup, args.limit)}
        print(json.dumps(result, indent=2, default=str))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
