#!/usr/bin/env python3
"""
run.py — cross-platform CLI wrapper for the trading system.

Imports skill scripts as modules and builds JSON arguments internally,
avoiding PowerShell quoting issues on Windows. Identical on Mac and Windows.

Usage:
    python run.py bootstrap [--download-history]
    python run.py fetch BTCUSDT [--limit 500] [--interval 15m]
    python run.py sentiment [--indicator fear_greed|funding] [--pair BTCUSDT]
    python run.py regime BTCUSDT [--interval 15m]
    python run.py analyze BTCUSDT [--interval 15m]
    python run.py size BTCUSDT long --entry 103000 --stop 101500 --target 106000 [--equity 10000]
    python run.py log new BTCUSDT breakout long \\
        --entry 103000 --stop 101500 --target 106000 --size 0.0333 --risk 0.5 \\
        --vol high --trend down --session overlap_lon_ny --reason "text" \\
        [--atr 240 --rsi 48 --vol-ratio 1.5]
    python run.py log update TRADE_UID --status closed_win [--exit-price N --r N --pnl N]
    python run.py journal [--since 7d] [--metrics]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent


# --------------------------------------------------------------------------- #
# module loader
# --------------------------------------------------------------------------- #

def _load(rel: str) -> ModuleType:
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(rel: str, argv: list[str]) -> None:
    """Load a skill script, patch sys.argv, call its main()."""
    old = sys.argv[:]
    sys.argv = [str(ROOT / rel)] + argv
    try:
        _load(rel).main()
    finally:
        sys.argv = old


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #

def cmd_bootstrap(args):
    argv = ["--download-history"] if args.download_history else []
    _run("scripts/bootstrap.py", argv)


def cmd_fetch(args):
    pair = args.pair.upper()
    is_binance = pair.endswith("USDT") or pair.endswith("USDC") or pair.endswith("BTC")
    out = str(ROOT / "shared" / "db" / "historical.duckdb")

    if is_binance:
        _run("skills/data-layer/scripts/binance_fetch.py", [
            "--pair", pair,
            "--interval", args.interval,
            "--limit", str(args.limit),
            "--output", out,
        ])
    else:
        # Use Yahoo Finance as fallback when OANDA credentials are not configured.
        # Check for OANDA key in env; if missing, route to yahoo_fetch.py.
        import os
        from pathlib import Path as _Path
        env_file = ROOT / ".env"
        oanda_key = os.environ.get("OANDA_API_KEY", "")
        if not oanda_key and env_file.exists():
            from dotenv import dotenv_values
            oanda_key = dotenv_values(str(env_file)).get("OANDA_API_KEY", "")

        if oanda_key:
            iv = args.interval.lower()
            if iv.endswith("m") and not iv.startswith("m"):
                granularity = f"M{iv[:-1]}"
            elif iv.endswith("h"):
                granularity = f"H{iv[:-1]}"
            else:
                granularity = iv.upper()
            _run("skills/data-layer/scripts/oanda_fetch.py", [
                "--pair", pair,
                "--granularity", granularity,
                "--count", str(args.limit),
                "--output", out,
            ])
        else:
            print(f"[fetch] OANDA_API_KEY not set — using Yahoo Finance for {pair}", file=__import__("sys").stderr)
            _run("skills/data-layer/scripts/yahoo_fetch.py", [
                "--pair", pair,
                "--interval", args.interval,
                "--limit", str(args.limit),
                "--output", out,
            ])


def cmd_scan(args):
    """Fetch → regime → analyze for all active pairs. Prints a compact summary."""
    import importlib.util as _ilu
    import yaml as _yaml

    pairs_cfg = ROOT / "shared" / "config" / "pairs.yaml"
    with open(pairs_cfg) as f:
        pairs = [p["pair"] for p in _yaml.safe_load(f).get("active", [])]

    results = []
    for pair in pairs:
        print(f"\n--- {pair} ---", flush=True)

        # 1. fetch
        try:
            _fetch_pair(pair, args.interval, args.limit)
        except Exception as e:
            print(f"  [fetch] ERROR: {e}", flush=True)
            results.append({"pair": pair, "error": str(e)})
            continue

        # 2. regime
        try:
            regime = _call_detect(pair, args.interval)
        except Exception as e:
            print(f"  [regime] ERROR: {e}", flush=True)
            results.append({"pair": pair, "error": str(e)})
            continue
        print(f"  regime : {regime.get('summary', '?')}", flush=True)

        # 3. analyze
        try:
            signal = _call_analyze(pair, args.interval)
        except Exception as e:
            print(f"  [analyze] ERROR: {e}", flush=True)
            results.append({"pair": pair, "regime": regime.get("summary"), "error": str(e)})
            continue
        sig = signal.get("signal", "none")
        print(f"  signal : {sig}", flush=True)
        if sig != "none":
            print(f"  levels : {signal.get('levels')}", flush=True)
            print(f"  confidence: {signal.get('confidence')}", flush=True)

        results.append({
            "pair": pair,
            "regime": regime.get("summary"),
            "signal": sig,
            "confidence": signal.get("confidence"),
            "levels": signal.get("levels"),
        })

    print("\n=== SCAN SUMMARY ===", flush=True)
    print(json.dumps(results, indent=2), flush=True)
    return results


def _fetch_pair(pair: str, interval: str, limit: int):
    """Fetch candles for a single pair, routing to the right fetcher."""
    import os
    out = str(ROOT / "shared" / "db" / "historical.duckdb")
    is_binance = pair.endswith("USDT") or pair.endswith("USDC") or pair.endswith("BTC")
    if is_binance:
        _run("skills/data-layer/scripts/binance_fetch.py", [
            "--pair", pair, "--interval", interval,
            "--limit", str(limit), "--output", out,
        ])
    else:
        env_file = ROOT / ".env"
        oanda_key = os.environ.get("OANDA_API_KEY", "")
        if not oanda_key and env_file.exists():
            from dotenv import dotenv_values
            oanda_key = dotenv_values(str(env_file)).get("OANDA_API_KEY", "")
        if oanda_key:
            iv = interval.lower()
            granularity = f"M{iv[:-1]}" if iv.endswith("m") else f"H{iv[:-1]}" if iv.endswith("h") else iv.upper()
            _run("skills/data-layer/scripts/oanda_fetch.py", [
                "--pair", pair, "--granularity", granularity,
                "--count", str(limit), "--output", out,
            ])
        else:
            _run("skills/data-layer/scripts/yahoo_fetch.py", [
                "--pair", pair, "--interval", interval,
                "--limit", str(limit), "--output", out,
            ])


def _call_detect(pair: str, interval: str) -> dict:
    """Import and call regime detector, return result dict."""
    import io, contextlib
    mod = _load("skills/regime-detector/scripts/detect.py")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        old = sys.argv[:]
        sys.argv = ["detect.py", "--pair", pair, "--interval", interval]
        try:
            mod.main()
        finally:
            sys.argv = old
    return json.loads(buf.getvalue())


def _call_analyze(pair: str, interval: str) -> dict:
    """Import and call breakout analyst, return result dict."""
    import io, contextlib
    mod = _load("skills/breakout-analyst/scripts/analyze.py")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        old = sys.argv[:]
        sys.argv = ["analyze.py", "--pair", pair, "--interval", interval]
        try:
            mod.main()
        finally:
            sys.argv = old
    return json.loads(buf.getvalue())


def cmd_sentiment(args):
    argv = ["--indicator", args.indicator]
    if args.pair:
        argv += ["--pair", args.pair.upper()]
    _run("skills/data-layer/scripts/sentiment_fetch.py", argv)


def cmd_regime(args):
    _run("skills/regime-detector/scripts/detect.py", [
        "--pair", args.pair.upper(),
        "--interval", args.interval,
    ])


def cmd_analyze(args):
    _run("skills/breakout-analyst/scripts/analyze.py", [
        "--pair", args.pair.upper(),
        "--interval", args.interval,
    ])


def cmd_size(args):
    _run("skills/risk-manager/scripts/calculate.py", [
        "size",
        "--pair", args.pair.upper(),
        "--direction", args.direction,
        "--entry", str(args.entry),
        "--stop", str(args.stop),
        "--target", str(args.target),
        "--equity", str(args.equity),
    ])


def cmd_log_new(args):
    # Build JSON dicts here — no shell quoting needed anywhere
    regime = json.dumps({
        "volatility": args.vol,
        "trend": args.trend,
        "session": args.session,
    })
    inputs: dict = {}
    if args.atr is not None:
        inputs["atr14"] = args.atr
    if args.rsi is not None:
        inputs["rsi14"] = args.rsi
    if args.vol_ratio is not None:
        inputs["vol_ratio"] = args.vol_ratio

    signal_ts = args.signal_ts or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    mod = _load("skills/journal/scripts/log_trade.py")
    ns = argparse.Namespace(
        db_path=str(ROOT / "shared" / "db" / "trades.db"),
        trade_uid=None,
        pair=args.pair.upper(),
        source=None,
        setup=args.setup,
        direction=args.direction,
        signal_ts=signal_ts,
        entry_price=args.entry,
        stop_price=args.stop,
        target_price=args.target,
        position_size=args.size,
        risk_pct=args.risk,
        regime=regime,
        reasoning=args.reason,
        inputs=json.dumps(inputs),
    )
    mod.cmd_new(ns)


def cmd_log_update(args):
    mod = _load("skills/journal/scripts/log_trade.py")
    ns = argparse.Namespace(
        db_path=str(ROOT / "shared" / "db" / "trades.db"),
        trade_uid=args.uid,
        status=args.status,
        entry_ts=None,
        exit_ts=args.exit_ts,
        entry_price=None,
        exit_price=args.exit_price,
        current_stop=None,
        r_multiple=args.r,
        pnl_pct=args.pnl,
        reasoning=args.reason,
        as_correction=False,
    )
    mod.cmd_update(ns)


def cmd_journal(args):
    argv = ["--since", args.since]
    if args.metrics:
        argv.append("--metrics")
    _run("skills/journal/scripts/query_history.py", argv)


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python run.py",
        description="Trading system — cross-platform wrapper",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="command", required=True)

    # bootstrap
    bs = sub.add_parser("bootstrap", help="Verify environment and optionally download history")
    bs.add_argument("--download-history", action="store_true",
                    help="Fetch 30 days of 15m history for all active pairs")
    bs.set_defaults(func=cmd_bootstrap)

    # fetch
    ft = sub.add_parser("fetch", help="Download OHLCV candles into DuckDB")
    ft.add_argument("pair", help="Pair symbol, e.g. BTCUSDT, EUR_USD, XAU_USD")
    ft.add_argument("--interval", default="15m", help="Candle interval (default: 15m)")
    ft.add_argument("--limit", type=int, default=500, help="Number of candles (default: 500)")
    ft.set_defaults(func=cmd_fetch)

    # sentiment
    se = sub.add_parser("sentiment", help="Fetch crypto sentiment indicators")
    se.add_argument("--indicator", default="fear_greed",
                    choices=["fear_greed", "funding"], help="Which indicator to fetch")
    se.add_argument("--pair", default=None, help="Pair for funding rate, e.g. BTCUSDT")
    se.set_defaults(func=cmd_sentiment)

    # scan
    sc = sub.add_parser("scan", help="Fetch + regime + analyze for all active pairs")
    sc.add_argument("--interval", default="15m")
    sc.add_argument("--limit", type=int, default=500)
    sc.set_defaults(func=cmd_scan)

    # regime
    rg = sub.add_parser("regime", help="Detect current market regime for a pair")
    rg.add_argument("pair", help="e.g. BTCUSDT")
    rg.add_argument("--interval", default="15m")
    rg.set_defaults(func=cmd_regime)

    # analyze
    az = sub.add_parser("analyze", help="Run breakout analyst on a pair")
    az.add_argument("pair", help="e.g. BTCUSDT")
    az.add_argument("--interval", default="15m")
    az.set_defaults(func=cmd_analyze)

    # size
    sz = sub.add_parser("size", help="Calculate position size for a trade")
    sz.add_argument("pair", help="e.g. BTCUSDT")
    sz.add_argument("direction", choices=["long", "short"])
    sz.add_argument("--entry", type=float, required=True, help="Entry price")
    sz.add_argument("--stop", type=float, required=True, help="Stop loss price")
    sz.add_argument("--target", type=float, required=True, help="Take profit price")
    sz.add_argument("--equity", type=float, default=10000, help="Account equity (default: 10000)")
    sz.set_defaults(func=cmd_size)

    # log
    lg = sub.add_parser("log", help="Journal: log a new signal or update an existing trade")
    lgsub = lg.add_subparsers(dest="log_cmd", required=True)

    ln = lgsub.add_parser("new", help="Log a new trade signal")
    ln.add_argument("pair", help="e.g. BTCUSDT")
    ln.add_argument("setup", help="Setup type, e.g. breakout")
    ln.add_argument("direction", choices=["long", "short"])
    ln.add_argument("--entry", type=float, required=True)
    ln.add_argument("--stop", type=float, required=True)
    ln.add_argument("--target", type=float, required=True)
    ln.add_argument("--size", type=float, required=True, help="Position size in base currency")
    ln.add_argument("--risk", type=float, required=True, help="Risk %% of equity, e.g. 0.5")
    ln.add_argument("--signal-ts", default=None, dest="signal_ts",
                    help="ISO timestamp (default: now UTC)")
    # Regime fields — no JSON needed
    ln.add_argument("--vol", required=True, choices=["low", "medium", "high"],
                    help="Volatility regime")
    ln.add_argument("--trend", required=True, choices=["up", "down", "range"],
                    help="Trend regime")
    ln.add_argument("--session", required=True,
                    help="Session, e.g. overlap_lon_ny, london, new_york, asia")
    ln.add_argument("--reason", required=True, help="Human-readable reasoning for the trade")
    # Indicator snapshot (all optional)
    ln.add_argument("--atr", type=float, default=None, help="ATR(14) value")
    ln.add_argument("--rsi", type=float, default=None, help="RSI(14) value")
    ln.add_argument("--vol-ratio", type=float, default=None, dest="vol_ratio",
                    help="Volume ratio vs 20-period average")
    ln.set_defaults(func=cmd_log_new)

    lu = lgsub.add_parser("update", help="Update status or exit data on an existing trade")
    lu.add_argument("uid", help="trade_uid to update")
    lu.add_argument("--status", choices=["signal", "open", "closed_win", "closed_loss",
                                          "closed_be", "expired"],
                    help="New status")
    lu.add_argument("--exit-price", type=float, default=None, dest="exit_price")
    lu.add_argument("--exit-ts", default=None, dest="exit_ts",
                    help="Exit timestamp (ISO)")
    lu.add_argument("--r", type=float, default=None, help="R-multiple achieved")
    lu.add_argument("--pnl", type=float, default=None, help="P&L as %%")
    lu.add_argument("--reason", default=None, help="Reason / notes for the update")
    lu.set_defaults(func=cmd_log_update)

    # journal
    jn = sub.add_parser("journal", help="Query the trade journal")
    jn.add_argument("--since", default="7d",
                    help="Lookback window: 7d, 30d, etc. (default: 7d)")
    jn.add_argument("--metrics", action="store_true", help="Include aggregate metrics")
    jn.set_defaults(func=cmd_journal)

    return ap


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
