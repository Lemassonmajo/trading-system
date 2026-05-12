#!/usr/bin/env python3
"""
Risk manager calculations.

Subcommands:
    size   - compute position size for a new signal  [implemented, do not modify]
    trail  - compute new trailing stop                [Phase 1 — Chandelier exit]
    check  - pre-trade limit checks                   [Phase 1 — daily/concurrent/corr]

The `size` subcommand is fully usable for backtest and paper trading from day one.
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    import yaml
except ImportError:
    yaml = None


# --------------------------------------------------------------------------- #
# Shared helpers                                                               #
# --------------------------------------------------------------------------- #

def load_risk_config(path: str) -> dict:
    if yaml is None:
        print("[risk] pyyaml not installed. pip install pyyaml", file=sys.stderr)
        sys.exit(2)
    p = Path(path)
    if not p.exists():
        print(f"[risk] config not found: {path}", file=sys.stderr)
        sys.exit(2)
    return yaml.safe_load(p.read_text())


def _open_db(db_path: str) -> Optional[sqlite3.Connection]:
    """Return a sqlite3.Connection to trades.db, or None if the file doesn't exist yet."""
    p = Path(db_path)
    if not p.exists():
        return None
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    return conn


def _load_trade(db_path: str, trade_uid: str) -> dict:
    """Load one trade row by uid. Raises on missing DB or missing trade."""
    p = Path(db_path)
    if not p.exists():
        raise FileNotFoundError(f"trades.db not found at {db_path}")
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT pair, direction, entry_price, stop_price, current_stop "
            "FROM trades WHERE trade_uid = ?",
            [trade_uid],
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError(f"trade_uid {trade_uid!r} not found in journal")
    return dict(row)


def _emit(obj: dict) -> None:
    print(json.dumps(obj, indent=2))


def _emit_hard(msg: str) -> None:
    print(json.dumps({"error": "invalid_input", "detail": msg}, indent=2), file=sys.stderr)
    sys.exit(2)


# --------------------------------------------------------------------------- #
# size — do not modify (implemented and tested)                               #
# --------------------------------------------------------------------------- #

def cmd_size(args):
    cfg = load_risk_config(args.config)
    risk_pct = cfg.get("risk_per_trade_pct", 0.5)
    min_rr = cfg.get("min_r_reward", 1.5)

    if args.direction == "long":
        stop_distance = args.entry - args.stop
        target_distance = args.target - args.entry
    else:
        stop_distance = args.stop - args.entry
        target_distance = args.entry - args.target

    if stop_distance <= 0:
        emit_reject("invalid_stop", {"stop_distance": stop_distance,
                                     "note": "stop must be on the protective side of entry"})

    rr = target_distance / stop_distance if stop_distance else 0
    if rr < min_rr:
        emit_reject("rr_below_minimum", {"rr": round(rr, 3), "min": min_rr})

    risk_usd = args.equity * (risk_pct / 100)
    raw_size = risk_usd / stop_distance
    # Lot rounding — pair-specific lots ideally in config; basic rounding for now
    size = round(raw_size, 4)
    position_value = size * args.entry

    result = {
        "skill": "risk-manager",
        "action": "size_trade",
        "pair": args.pair,
        "approved": True,
        "position_size": size,
        "position_value": round(position_value, 2),
        "risk_value": round(risk_usd, 2),
        "risk_pct": risk_pct,
        "stop_distance": round(stop_distance, 5),
        "target_distance": round(target_distance, 5),
        "rr": round(rr, 3),
        "rationale": (f"{risk_pct}% of {args.equity} = {risk_usd:.2f} risk. "
                      f"Stop distance {stop_distance:.4f}. "
                      f"Raw size {raw_size:.6f} → rounded {size}. "
                      f"R:R {rr:.2f} ≥ minimum {min_rr}."),
    }
    print(json.dumps(result, indent=2))


# --------------------------------------------------------------------------- #
# trail — Chandelier exit with breakeven and partial take-profit support      #
# --------------------------------------------------------------------------- #

def cmd_trail(args):
    cfg = load_risk_config(args.config)
    trail_cfg = cfg.get("trailing", {})
    method = trail_cfg.get("method", "chandelier")

    if method != "chandelier":
        _emit_hard(f"trailing method {method!r} not implemented; only 'chandelier' supported in Phase 1")

    period = trail_cfg.get("chandelier_period", 22)
    atr_mult = trail_cfg.get("chandelier_atr_mult", 3)
    breakeven_r = trail_cfg.get("move_to_breakeven_at", 1.0)

    # ------------------------------------------------------------------ #
    # Load trade from journal                                              #
    # ------------------------------------------------------------------ #
    try:
        trade = _load_trade(args.db_path, args.trade_uid)
    except (FileNotFoundError, ValueError) as e:
        print(json.dumps({"error": type(e).__name__, "detail": str(e)}, indent=2),
              file=sys.stderr)
        sys.exit(2)

    direction = trade["direction"]
    entry_price = trade["entry_price"]
    original_stop = trade["stop_price"]
    # current_stop from DB if set, else fall back to the original stop
    current_stop = trade["current_stop"] if trade["current_stop"] is not None else original_stop

    if args.current_atr is None or args.current_atr <= 0:
        _emit_hard("--current-atr must be a positive float")

    # ------------------------------------------------------------------ #
    # Chandelier calculation                                               #
    # ------------------------------------------------------------------ #
    atr_contribution = atr_mult * args.current_atr

    if direction == "long":
        if args.current_candle_high is None:
            _emit_hard("--current-candle-high is required for a long trail")
        chandelier_stop = args.current_candle_high - atr_contribution
        anchor = args.current_candle_high
        anchor_label = f"{period}-bar high {anchor}"

        # Breakeven: if unrealized ≥ breakeven_r × original_risk, floor at entry
        if args.current_price is not None and entry_price is not None and original_stop is not None:
            original_risk = entry_price - original_stop
            if original_risk > 0:
                unrealized_r = (args.current_price - entry_price) / original_risk
                if unrealized_r >= breakeven_r:
                    chandelier_stop = max(chandelier_stop, entry_price)

        # Ratchet: stops can only move up for longs
        new_stop = max(chandelier_stop, current_stop)

    else:  # short
        if args.current_candle_low is None:
            _emit_hard("--current-candle-low is required for a short trail")
        chandelier_stop = args.current_candle_low + atr_contribution
        anchor = args.current_candle_low
        anchor_label = f"{period}-bar low {anchor}"

        # Breakeven: floor at entry for shorts (stop moves down)
        if args.current_price is not None and entry_price is not None and original_stop is not None:
            original_risk = original_stop - entry_price
            if original_risk > 0:
                unrealized_r = (entry_price - args.current_price) / original_risk
                if unrealized_r >= breakeven_r:
                    chandelier_stop = min(chandelier_stop, entry_price)

        # Ratchet: stops can only move down for shorts
        new_stop = min(chandelier_stop, current_stop)

    op = "+" if direction == "short" else "-"
    rationale_parts = [
        f"{anchor_label} {op} {atr_mult}×ATR({atr_contribution:.4g}) = {chandelier_stop:.6g}",
    ]
    if new_stop == current_stop:
        rationale_parts.append("no improvement over current stop, unchanged")
    else:
        direction_word = "higher" if direction == "long" else "lower"
        rationale_parts.append(f"{direction_word} than previous stop {current_stop:.6g}")

    _emit({
        "skill": "risk-manager",
        "action": "update_stop",
        "trade_uid": args.trade_uid,
        "pair": trade["pair"],
        "direction": direction,
        "previous_stop": round(current_stop, 8),
        "new_stop": round(new_stop, 8),
        "stop_moved": new_stop != current_stop,
        "method": f"chandelier_{period}_{atr_mult}",
        "rationale": ". ".join(rationale_parts) + ".",
    })


# --------------------------------------------------------------------------- #
# check — pre-trade gate: daily limit, concurrent, correlation                #
# --------------------------------------------------------------------------- #

def _build_corr_groups(corr_cfg: dict) -> dict:
    """
    Resolve correlation groups from risk.yaml into a mapping:
        pair → (group_name, anti_usd_direction)
    anti_usd_direction is the trade direction that represents anti-USD exposure:
      - forex_usd_group: "long" (USD is quote; long = short USD)
      - usd_base_group:  "short" (USD is base; short = short USD)
      - crypto_group:    None (same-direction rule, not USD-aware)
    """
    groups = {}
    for pair in corr_cfg.get("crypto_group", ["BTCUSDT", "ETHUSDT", "SOLUSDT"]):
        groups[pair] = ("crypto", None)
    for pair in corr_cfg.get("forex_usd_group", []):
        groups[pair] = ("forex_usd", "long")
    for pair in corr_cfg.get("usd_base_group", []):
        groups[pair] = ("usd_base", "short")
    return groups


def _corr_count(conn: sqlite3.Connection, group_pairs: list, direction: str) -> int:
    placeholders = ",".join("?" * len(group_pairs))
    return conn.execute(
        f"SELECT count(*) FROM trades "
        f"WHERE pair IN ({placeholders}) AND direction = ? AND status = 'entered'",
        [*group_pairs, direction],
    ).fetchone()[0]


def cmd_check(args):
    cfg = load_risk_config(args.config)
    max_concurrent = cfg.get("max_concurrent_trades", 3)
    daily_limit = cfg.get("daily_loss_limit_pct", 1.5)
    max_dd = cfg.get("max_drawdown_pct", 10)
    corr_cfg = cfg.get("correlation_limit", {})
    corr_limit = corr_cfg.get("same_direction_correlated", 2)
    usd_aware = corr_cfg.get("usd_strength_aware", False)
    corr_groups = _build_corr_groups(corr_cfg)

    today = datetime.now(timezone.utc).date().isoformat()
    conn = _open_db(args.db_path)

    # --- Collect state (soft-zero defaults when no journal yet) ---
    drawdown_pct = 0.0
    equity = None
    daily_loss_pct = 0.0
    blocked = False
    open_count = 0
    group_corr_count = 0    # same-direction count within the pair's correlation group
    anti_usd_count = 0      # anti-USD open positions (for usd_strength_aware)

    if conn is not None:
        try:
            eq_row = conn.execute(
                "SELECT equity, drawdown_pct FROM equity_curve ORDER BY ts DESC LIMIT 1"
            ).fetchone()
            if eq_row:
                equity = float(eq_row["equity"])
                drawdown_pct = float(eq_row["drawdown_pct"])

            d_row = conn.execute(
                "SELECT daily_loss_pct, blocked FROM daily_state WHERE date = ?", [today]
            ).fetchone()
            if d_row:
                daily_loss_pct = float(d_row["daily_loss_pct"])
                blocked = bool(d_row["blocked"])

            open_count = conn.execute(
                "SELECT count(*) FROM trades WHERE status = 'entered'"
            ).fetchone()[0]

            # Same-direction count within the pair's group
            if args.pair in corr_groups:
                group_name, anti_dir = corr_groups[args.pair]
                # Collect all pairs in the same group
                group_pairs = [p for p, (g, _) in corr_groups.items() if g == group_name]
                group_corr_count = _corr_count(conn, group_pairs, args.direction)

            # Anti-USD count: applies when usd_strength_aware is on
            if usd_aware:
                # forex_usd_group: LONG positions are anti-USD
                forex_usd_pairs = corr_cfg.get("forex_usd_group", [])
                # usd_base_group: SHORT positions are anti-USD
                usd_base_pairs = corr_cfg.get("usd_base_group", [])
                anti_usd_count = (
                    (_corr_count(conn, forex_usd_pairs, "long")  if forex_usd_pairs else 0)
                  + (_corr_count(conn, usd_base_pairs,  "short") if usd_base_pairs  else 0)
                )

        finally:
            conn.close()

    # ------------------------------------------------------------------ #
    # Gate checks — fail-fast, ordered by severity                        #
    # ------------------------------------------------------------------ #

    # 1. System halted
    if drawdown_pct >= max_dd:
        _emit_check_reject(args, "system_halted_max_drawdown",
                           {"drawdown_pct": round(drawdown_pct, 4), "limit": max_dd})
        return

    # 2. Daily loss limit
    if blocked or daily_loss_pct >= daily_limit:
        _emit_check_reject(args, "daily_loss_limit_hit",
                           {"daily_loss_pct": round(daily_loss_pct, 4),
                            "limit": daily_limit, "blocked": blocked})
        return

    # 3. Max concurrent positions
    if open_count >= max_concurrent:
        _emit_check_reject(args, "max_concurrent_trades_reached",
                           {"open_count": open_count, "max": max_concurrent})
        return

    # 4. Same-direction group correlation (crypto or forex)
    if args.pair in corr_groups and group_corr_count >= corr_limit:
        group_name, _ = corr_groups[args.pair]
        _emit_check_reject(args, "correlation_limit_breached",
                           {"group": group_name,
                            "direction": args.direction,
                            "open_correlated": group_corr_count,
                            "limit": corr_limit})
        return

    # 5. Anti-USD concentration (usd_strength_aware)
    # Logic: forex_usd_group LONG + usd_base_group SHORT both = anti-USD.
    # No netting: anti and pro USD positions count independently per side.
    # New trade is anti-USD if: pair in forex_usd_group and direction == "long",
    #                        or: pair in usd_base_group  and direction == "short".
    if usd_aware:
        forex_usd_pairs = set(corr_cfg.get("forex_usd_group", []))
        usd_base_pairs  = set(corr_cfg.get("usd_base_group", []))
        is_anti_usd = (
            (args.pair in forex_usd_pairs and args.direction == "long")
            or (args.pair in usd_base_pairs  and args.direction == "short")
        )
        if is_anti_usd and anti_usd_count >= corr_limit:
            _emit_check_reject(args, "correlation_limit_breached",
                               {"group": "anti_usd",
                                "direction": args.direction,
                                "open_anti_usd": anti_usd_count,
                                "limit": corr_limit,
                                "note": ("forex_usd_group long + usd_base_group short "
                                         "both count as anti-USD; no netting applied")})
            return

    # ------------------------------------------------------------------ #
    # Approved                                                             #
    # ------------------------------------------------------------------ #
    group_info = corr_groups.get(args.pair)
    _emit({
        "skill": "risk-manager",
        "action": "check_trade",
        "pair": args.pair,
        "direction": args.direction,
        "approved": True,
        "checks": {
            "daily_loss_pct": round(daily_loss_pct, 4),
            "daily_limit": daily_limit,
            "open_positions": open_count,
            "max_concurrent": max_concurrent,
            "group_corr_count": group_corr_count if group_info else None,
            "corr_limit": corr_limit,
            "anti_usd_count": anti_usd_count if usd_aware else None,
            "drawdown_pct": round(drawdown_pct, 4),
            "equity": equity,
        },
    })


def _emit_check_reject(args, reason: str, details: dict) -> None:
    _emit({
        "skill": "risk-manager",
        "action": "check_trade",
        "pair": args.pair,
        "direction": args.direction,
        "approved": False,
        "reason": reason,
        "details": details,
    })


# --------------------------------------------------------------------------- #
# emit_reject helper used by size (keep signature identical)                  #
# --------------------------------------------------------------------------- #

def emit_reject(reason: str, details: dict) -> None:
    print(json.dumps({
        "skill": "risk-manager",
        "action": "size_trade",
        "approved": False,
        "reason": reason,
        "details": details,
    }, indent=2))
    sys.exit(0)


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="shared/config/risk.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # ---- size ----
    s = sub.add_parser("size")
    s.add_argument("--pair", required=True)
    s.add_argument("--direction", required=True, choices=["long", "short"])
    s.add_argument("--entry", type=float, required=True)
    s.add_argument("--stop", type=float, required=True)
    s.add_argument("--target", type=float, required=True)
    s.add_argument("--equity", type=float, required=True)
    s.set_defaults(func=cmd_size)

    # ---- trail ----
    t = sub.add_parser("trail")
    t.add_argument("--trade-uid", required=True,
                   help="Unique trade ID from the journal (trades.db)")
    t.add_argument("--current-candle-high", type=float, default=None,
                   help="Highest high over the last chandelier_period bars (long trail anchor)")
    t.add_argument("--current-candle-low", type=float, default=None,
                   help="Lowest low over the last chandelier_period bars (short trail anchor)")
    t.add_argument("--current-atr", type=float, required=True,
                   help="ATR(chandelier_period) at the current candle")
    t.add_argument("--current-price", type=float, default=None,
                   help="Current close price — used for breakeven check (optional)")
    t.add_argument("--db-path", default="shared/db/trades.db",
                   help="Path to trades.db journal")
    t.set_defaults(func=cmd_trail)

    # ---- check ----
    c = sub.add_parser("check")
    c.add_argument("--pair", required=True)
    c.add_argument("--direction", required=True, choices=["long", "short"])
    c.add_argument("--db-path", default="shared/db/trades.db",
                   help="Path to trades.db journal")
    c.set_defaults(func=cmd_check)

    return ap


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
