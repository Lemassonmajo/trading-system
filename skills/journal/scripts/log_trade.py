#!/usr/bin/env python3
"""
Log a new signal or update an existing trade in the journal.

Modes:
    new     - insert a fresh signal row (status=signal by default)
    update  - update an existing trade (entry, stop change, close, etc.)

The journal is append-only for *closed* trades. Once status is in
closed_win / closed_loss / closed_be / expired, update will refuse and
require --as-correction which creates a child row linking parent_trade_id.

Usage:
    python log_trade.py new --pair BTCUSDT --setup breakout --direction long ...
    python log_trade.py update --trade-uid <uid> --status closed_win ...
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

CLOSED_STATUSES = {"closed_win", "closed_loss", "closed_be", "expired"}


def connect(db_path: str) -> sqlite3.Connection:
    p = Path(db_path)
    if not p.exists():
        print(f"[journal] db not found at {db_path}. Run init_db.py first.", file=sys.stderr)
        sys.exit(2)
    return sqlite3.connect(str(p))


def cmd_new(args):
    conn = connect(args.db_path)
    cur = conn.cursor()

    trade_uid = args.trade_uid or f"{args.pair}-{args.signal_ts}-{args.setup}"
    source = args.source or _infer_source(args.pair)

    # Validate JSON
    try:
        json.loads(args.regime)
        json.loads(args.inputs)
    except json.JSONDecodeError as e:
        print(f"[journal] invalid JSON in --regime or --inputs: {e}", file=sys.stderr)
        sys.exit(2)

    try:
        cur.execute("""
            INSERT INTO trades (
                trade_uid, pair, source, setup, direction, status, signal_ts,
                entry_price, stop_price, target_price, position_size, risk_pct,
                regime_snapshot, reasoning, inputs_snapshot
            ) VALUES (?, ?, ?, ?, ?, 'signal', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            trade_uid, args.pair, source, args.setup, args.direction, args.signal_ts,
            args.entry_price, args.stop_price, args.target_price,
            args.position_size, args.risk_pct,
            args.regime, args.reasoning, args.inputs,
        ))
        conn.commit()
        print(json.dumps({"trade_uid": trade_uid, "status": "signal", "id": cur.lastrowid}))
    except sqlite3.IntegrityError as e:
        print(f"[journal] duplicate trade_uid or constraint failure: {e}", file=sys.stderr)
        sys.exit(2)
    finally:
        conn.close()


def cmd_update(args):
    conn = connect(args.db_path)
    cur = conn.cursor()
    cur.row_factory = sqlite3.Row

    cur.execute("SELECT * FROM trades WHERE trade_uid = ?", (args.trade_uid,))
    row = cur.fetchone()
    if not row:
        print(f"[journal] trade_uid not found: {args.trade_uid}", file=sys.stderr)
        sys.exit(2)

    row = dict(row)
    if row["status"] in CLOSED_STATUSES and not args.as_correction:
        print(f"[journal] trade is closed ({row['status']}). Use --as-correction "
              "to create a child correction row.", file=sys.stderr)
        sys.exit(2)

    if args.as_correction:
        # Create a child correction row that snapshots the new state.
        new_uid = f"{args.trade_uid}-correction-{args.exit_ts or 'now'}"
        cur.execute("""
            INSERT INTO trades (
                trade_uid, pair, source, setup, direction, status, signal_ts,
                entry_ts, exit_ts, entry_price, exit_price,
                stop_price, target_price, current_stop, position_size, risk_pct,
                r_multiple, pnl_pct,
                regime_snapshot, reasoning, inputs_snapshot, parent_trade_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            new_uid, row["pair"], row["source"], row["setup"], row["direction"],
            args.status or row["status"], row["signal_ts"],
            args.entry_ts or row["entry_ts"], args.exit_ts or row["exit_ts"],
            args.entry_price if args.entry_price is not None else row["entry_price"],
            args.exit_price  if args.exit_price  is not None else row["exit_price"],
            row["stop_price"], row["target_price"],
            args.current_stop if args.current_stop is not None else row["current_stop"],
            row["position_size"], row["risk_pct"],
            args.r_multiple if args.r_multiple is not None else row["r_multiple"],
            args.pnl_pct    if args.pnl_pct    is not None else row["pnl_pct"],
            row["regime_snapshot"],
            args.reasoning or f"correction of {args.trade_uid}",
            row["inputs_snapshot"], row["id"],
        ))
        conn.commit()
        print(json.dumps({"trade_uid": new_uid, "status": args.status or row["status"],
                          "parent_trade_id": row["id"], "kind": "correction"}))
    else:
        fields, values = [], []
        for attr in ("status", "entry_ts", "exit_ts", "entry_price", "exit_price",
                     "current_stop", "r_multiple", "pnl_pct"):
            val = getattr(args, attr, None)
            if val is not None:
                fields.append(f"{attr} = ?")
                values.append(val)
        if not fields:
            print("[journal] nothing to update", file=sys.stderr)
            sys.exit(2)
        values.append(args.trade_uid)
        cur.execute(f"UPDATE trades SET {', '.join(fields)} WHERE trade_uid = ?", values)
        conn.commit()
        print(json.dumps({"trade_uid": args.trade_uid, "updated_fields": [f.split(' ')[0] for f in fields]}))

    conn.close()


def _infer_source(pair: str) -> str:
    if pair.endswith("USDT") or pair.endswith("USDC") or pair.endswith("BTC"):
        return "binance"
    return "oanda"


def build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default="shared/db/trades.db")
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new")
    n.add_argument("--trade-uid", default=None)
    n.add_argument("--pair", required=True)
    n.add_argument("--source", default=None)
    n.add_argument("--setup", required=True)
    n.add_argument("--direction", required=True, choices=["long", "short"])
    n.add_argument("--signal-ts", required=True)
    n.add_argument("--entry-price", type=float, required=True)
    n.add_argument("--stop-price", type=float, required=True)
    n.add_argument("--target-price", type=float, required=True)
    n.add_argument("--position-size", type=float, required=True)
    n.add_argument("--risk-pct", type=float, required=True)
    n.add_argument("--regime", required=True, help="JSON string")
    n.add_argument("--reasoning", required=True)
    n.add_argument("--inputs", required=True, help="JSON string with indicator snapshot")
    n.set_defaults(func=cmd_new)

    u = sub.add_parser("update")
    u.add_argument("--trade-uid", required=True)
    u.add_argument("--status")
    u.add_argument("--entry-ts")
    u.add_argument("--exit-ts")
    u.add_argument("--entry-price", type=float)
    u.add_argument("--exit-price", type=float)
    u.add_argument("--current-stop", type=float)
    u.add_argument("--r-multiple", type=float)
    u.add_argument("--pnl-pct", type=float)
    u.add_argument("--reasoning")
    u.add_argument("--as-correction", action="store_true",
                   help="create a child correction row instead of updating in place")
    u.set_defaults(func=cmd_update)

    return ap


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
