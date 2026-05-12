#!/usr/bin/env python3
"""
Initialize the trade journal SQLite DB. Idempotent.

Usage:
    python init_db.py
    python init_db.py --db-path /custom/path/trades.db
"""
import argparse
import sqlite3
import sys
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_uid       TEXT NOT NULL UNIQUE,
    pair            TEXT NOT NULL,
    source          TEXT NOT NULL,
    setup           TEXT NOT NULL,
    direction       TEXT NOT NULL CHECK (direction IN ('long','short')),
    status          TEXT NOT NULL CHECK (status IN (
                        'signal','entered','closed_win','closed_loss',
                        'closed_be','expired','cancelled')),
    signal_ts       TEXT NOT NULL,
    entry_ts        TEXT,
    exit_ts         TEXT,
    entry_price     REAL,
    exit_price      REAL,
    stop_price      REAL NOT NULL,
    target_price    REAL NOT NULL,
    current_stop    REAL,
    position_size   REAL NOT NULL,
    risk_pct        REAL NOT NULL,
    r_multiple      REAL,
    pnl_pct         REAL,
    regime_snapshot TEXT NOT NULL,
    reasoning       TEXT NOT NULL,
    inputs_snapshot TEXT NOT NULL,
    parent_trade_id INTEGER REFERENCES trades(id),
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_trades_pair    ON trades(pair);
CREATE INDEX IF NOT EXISTS idx_trades_setup   ON trades(setup);
CREATE INDEX IF NOT EXISTS idx_trades_status  ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_signal_ts ON trades(signal_ts);

CREATE TABLE IF NOT EXISTS equity_curve (
    ts              TEXT PRIMARY KEY,
    equity          REAL NOT NULL,
    drawdown_pct    REAL NOT NULL,
    open_positions  INTEGER NOT NULL DEFAULT 0,
    source          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_state (
    date            TEXT PRIMARY KEY,
    daily_loss_pct  REAL NOT NULL DEFAULT 0,
    trades_today    INTEGER NOT NULL DEFAULT 0,
    blocked         INTEGER NOT NULL DEFAULT 0 CHECK (blocked IN (0,1))
);

CREATE TABLE IF NOT EXISTS consensus_weights (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    effective_from  TEXT NOT NULL,
    weights_json    TEXT NOT NULL,
    notes           TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
    print(f"[journal] initialized at {db_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default="shared/db/trades.db")
    args = ap.parse_args()
    try:
        init_db(Path(args.db_path))
    except Exception as e:
        print(f"[journal] init failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
