#!/usr/bin/env python3
"""
Regime detector — Phase 1 implementation.

Classifies the current market regime across three axes per SKILL.md:
  - volatility (low/medium/high)  : ATR(14)% vs 90-day median
  - trend      (up/down/range)    : ADX(14) + EMA(20/50/200) alignment
  - session    (asia/london/...)  : UTC hour bands

Reads OHLCV from `shared/db/historical.duckdb` (table `ohlcv`,
filled by data-layer fetchers) and pair metadata from
`shared/config/pairs.yaml`.

Exports the pure function

    detect(pair, interval, db_path, pairs_cfg_path, asof=None) -> dict

so that downstream skills (breakout-analyst, backtest) can import and
reuse the exact same code path. The `asof` argument lets the backtest
walk historical candles deterministically — without it, the function
uses the latest candle present in the DB.

Indicator engine is pure pandas/numpy. `pandas-ta` is allowed as a
fallback dependency per SKILL.md but is intentionally NOT used here:
its 0.3.14b release has known fragility with NumPy 2.x, and Wilder
smoothing / EMA / Bollinger bands are short, well-understood routines.
Manual implementation = deterministic, dependency-light, testable.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pandas as pd

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

try:
    import duckdb
except ImportError:  # pragma: no cover
    duckdb = None


# --------------------------------------------------------------------------- #
# Indicator helpers (pure)                                                    #
# --------------------------------------------------------------------------- #

def _wilder_smoothing(series: pd.Series, period: int) -> pd.Series:
    """Wilder's RMA: seed with SMA of first `period`, then
        rma[i] = (rma[i-1]*(period-1) + x[i]) / period

    Differs from pandas' ewm(alpha=1/period, adjust=False) in the seed
    value; matches the canonical TA definition used by Welles Wilder
    in ATR/ADX/RSI.
    """
    arr = series.to_numpy(dtype=float)
    n = arr.shape[0]
    out = np.full(n, np.nan)
    if n < period:
        return pd.Series(out, index=series.index)
    # seed = SMA of first `period` valid observations
    seed_slice = arr[:period]
    if np.isnan(seed_slice).all():
        return pd.Series(out, index=series.index)
    out[period - 1] = np.nanmean(seed_slice)
    for i in range(period, n):
        prev = out[i - 1]
        if np.isnan(arr[i]):
            out[i] = prev
        else:
            out[i] = (prev * (period - 1) + arr[i]) / period
    return pd.Series(out, index=series.index)


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """True ATR with Wilder smoothing. Expects columns h, l, c."""
    high = df["h"].astype(float)
    low = df["l"].astype(float)
    close_prev = df["c"].astype(float).shift(1)
    tr = pd.concat(
        [
            (high - low).abs(),
            (high - close_prev).abs(),
            (low - close_prev).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return _wilder_smoothing(tr, period)


def compute_adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ADX(14) with Wilder smoothing of +DM / -DM / DX."""
    high = df["h"].astype(float)
    low = df["l"].astype(float)
    close_prev = df["c"].astype(float).shift(1)
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=df.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=df.index,
    )
    tr = pd.concat(
        [
            (high - low).abs(),
            (high - close_prev).abs(),
            (low - close_prev).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = _wilder_smoothing(tr, period).replace(0, np.nan)
    plus_di = 100.0 * _wilder_smoothing(plus_dm, period) / atr
    minus_di = 100.0 * _wilder_smoothing(minus_dm, period) / atr
    di_sum = (plus_di + minus_di).replace(0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / di_sum
    adx = _wilder_smoothing(dx, period)
    return adx


def compute_ema(series: pd.Series, period: int) -> pd.Series:
    return series.astype(float).ewm(span=period, adjust=False).mean()


def compute_bb_width(close: pd.Series, period: int = 20, k: float = 2.0) -> pd.Series:
    """(upper - lower) / middle, using SMA + population stdev."""
    c = close.astype(float)
    middle = c.rolling(period).mean()
    std = c.rolling(period).std(ddof=0)
    upper = middle + k * std
    lower = middle - k * std
    return (upper - lower) / middle


# --------------------------------------------------------------------------- #
# Classifiers (pure)                                                          #
# --------------------------------------------------------------------------- #

def classify_volatility(atr_pct: float, median_atr_pct: float) -> str:
    # SKILL.md: low : ATR% < 0.7×med ; medium : 0.7×med ≤ ATR% ≤ 1.4×med ; high : ATR% > 1.4×med
    # eps absorbs float rounding so the exact-boundary cases land in `medium` per spec.
    if median_atr_pct is None or np.isnan(median_atr_pct) or median_atr_pct <= 0:
        return "medium"  # safest default when context missing
    ratio = atr_pct / median_atr_pct
    eps = 1e-9
    if ratio < 0.7 - eps:
        return "low"
    if ratio > 1.4 + eps:
        return "high"
    return "medium"


def classify_trend(
    adx: float,
    ema20: float,
    ema50: float,
    ema200: float,
    close: float,
) -> Tuple[str, str]:
    """Returns (regime, price_vs_ema50)."""
    price_vs = "above" if close > ema50 else "below"
    if any(np.isnan(x) for x in (adx, ema20, ema50, ema200)):
        return "range", price_vs
    aligned_up = (ema20 > ema50 > ema200) and (close > ema50)
    aligned_dn = (ema20 < ema50 < ema200) and (close < ema50)
    if adx >= 20 and aligned_up:
        return "up", price_vs
    if adx >= 20 and aligned_dn:
        return "down", price_vs
    return "range", price_vs


SESSION_BANDS = [
    (0, 8, "asia"),
    (8, 13, "london"),
    (13, 16, "overlap_lon_ny"),
    (16, 21, "ny"),
    (21, 24, "dead"),
]


def classify_session(ts: datetime, is_crypto: bool) -> Tuple[str, bool]:
    """Returns (regime, is_active_for_pair).
    Crypto pairs track session label but are always active (24/7).
    Forex/XAU are inactive during the 'dead' window.
    """
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    hour = ts.astimezone(timezone.utc).hour
    label = "dead"
    for lo, hi, name in SESSION_BANDS:
        if lo <= hour < hi:
            label = name
            break
    if is_crypto:
        return label, True
    return label, (label != "dead")


# --------------------------------------------------------------------------- #
# I/O                                                                          #
# --------------------------------------------------------------------------- #

def _load_pairs_cfg(path: Path) -> dict:
    if yaml is None:
        raise RuntimeError("pyyaml not installed (pip install pyyaml)")
    if not path.exists():
        raise FileNotFoundError(f"pairs config not found: {path}")
    return yaml.safe_load(path.read_text()) or {}


def _pair_meta(pair: str, pairs_cfg: dict) -> dict:
    for entry in pairs_cfg.get("active", []) or []:
        if isinstance(entry, dict) and entry.get("pair") == pair:
            return entry
    raise ValueError(
        f"pair {pair!r} not found in pairs.yaml active list. "
        f"Add it to shared/config/pairs.yaml under `active:` first."
    )


def _is_crypto(meta: dict) -> bool:
    return meta.get("source") == "binance"


def _load_candles(
    conn,
    pair: str,
    interval: str,
    asof: Optional[str],
    limit: int,
) -> pd.DataFrame:
    if asof:
        q = (
            "SELECT ts, o, h, l, c, v FROM ohlcv "
            "WHERE pair = ? AND interval = ? AND ts <= ? "
            "ORDER BY ts DESC LIMIT ?"
        )
        df = conn.execute(q, [pair, interval, asof, limit]).fetch_df()
    else:
        q = (
            "SELECT ts, o, h, l, c, v FROM ohlcv "
            "WHERE pair = ? AND interval = ? "
            "ORDER BY ts DESC LIMIT ?"
        )
        df = conn.execute(q, [pair, interval, limit]).fetch_df()
    df = df.sort_values("ts").reset_index(drop=True)
    return df


# --------------------------------------------------------------------------- #
# Detection entry point                                                        #
# --------------------------------------------------------------------------- #

SHORT_WINDOW = 250          # enough for EMA200 + ATR14 + ADX14 to stabilize
LONG_WINDOW = 8800          # ~90d of 15m candles plus a small buffer
INTERVAL_TO_MINUTES = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
    "1h": 60, "2h": 120, "4h": 240, "1d": 1440,
    "M15": 15, "H1": 60,  # OANDA aliases
}


def _candles_per_day(interval: str) -> int:
    mins = INTERVAL_TO_MINUTES.get(interval)
    if not mins:
        return 96  # safe default ~ 15m
    return max(1, (24 * 60) // mins)


def _build_summary(vol: str, trend: str, session: str, dnt: bool) -> str:
    if dnt:
        return f"do-not-trade: {vol}-vol {trend} in {session} session"
    note = ""
    if vol == "low" and trend == "range":
        note = " — favorable for breakout"
    elif vol == "medium" and trend == "up":
        note = " — favorable for breakout long"
    elif vol == "medium" and trend == "down":
        note = " — favorable for breakout short"
    elif vol == "high":
        note = " — high-vol, expect false breakouts"
    return f"{vol}-vol {trend} in {session}{note}"


def _normalize_ts(raw) -> datetime:
    """Normalize DuckDB timestamp (usually naive UTC) to tz-aware UTC."""
    t = pd.Timestamp(raw)
    if t.tz is None:
        t = t.tz_localize("UTC")
    else:
        t = t.tz_convert("UTC")
    return t.to_pydatetime()


def detect(
    pair: str,
    interval: str,
    db_path: Path,
    pairs_cfg_path: Path,
    asof: Optional[str] = None,
) -> dict:
    """Pure function — returns the JSON-serializable dict per SKILL.md.

    Raises ValueError / FileNotFoundError / RuntimeError on hard errors.
    Returns `{"error": "...", ...}` for soft errors (insufficient data).
    """
    if duckdb is None:
        raise RuntimeError("duckdb not installed (pip install duckdb)")
    if not Path(db_path).exists():
        raise FileNotFoundError(f"DuckDB not found at {db_path}")

    pairs_cfg = _load_pairs_cfg(Path(pairs_cfg_path))
    meta = _pair_meta(pair, pairs_cfg)
    is_crypto = _is_crypto(meta)

    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        df_short = _load_candles(conn, pair, interval, asof, SHORT_WINDOW)
        df_long = _load_candles(conn, pair, interval, asof, LONG_WINDOW)
    finally:
        conn.close()

    if len(df_short) < 210:
        return {
            "error": "insufficient_data",
            "pair": pair,
            "interval": interval,
            "have": int(len(df_short)),
            "need": 210,
            "hint": "Run data-layer/scripts/binance_fetch.py or oanda_fetch.py first",
        }

    # ----- short-window indicators ------------------------------------------
    atr_series = compute_atr(df_short, 14)
    adx_series = compute_adx(df_short, 14)
    ema20 = compute_ema(df_short["c"], 20)
    ema50 = compute_ema(df_short["c"], 50)
    ema200 = compute_ema(df_short["c"], 200)
    bbw_series = compute_bb_width(df_short["c"], 20, 2.0)

    last_ts = _normalize_ts(df_short["ts"].iloc[-1])
    close = float(df_short["c"].iloc[-1])
    atr14 = float(atr_series.iloc[-1])
    atr_pct_now = (atr14 / close) if close > 0 else float("nan")

    # ----- long-window ATR% median ------------------------------------------
    warnings: list[str] = []
    cpd = _candles_per_day(interval)
    if len(df_long) >= max(210, 14 + 1):
        atr_long = compute_atr(df_long, 14)
        atr_pct_long = (atr_long / df_long["c"].astype(float)).dropna()
        # cap to the last 90 days of available data
        cap = 90 * cpd
        if len(atr_pct_long) > cap:
            atr_pct_long = atr_pct_long.iloc[-cap:]
        median_90d = float(atr_pct_long.median())
        days_in_window = len(atr_pct_long) / cpd
        if days_in_window < 90:
            warnings.append(
                f"median_window_partial:{days_in_window:.1f}d_available"
            )
    else:
        median_90d = float(atr_pct_now)
        warnings.append("median_window_partial:short_window_only")

    # ----- classification ----------------------------------------------------
    vol_regime = classify_volatility(atr_pct_now, median_90d)
    trend_regime, price_vs_ema50 = classify_trend(
        float(adx_series.iloc[-1]),
        float(ema20.iloc[-1]),
        float(ema50.iloc[-1]),
        float(ema200.iloc[-1]),
        close,
    )
    session_regime, is_active = classify_session(last_ts, is_crypto)

    # ----- do_not_trade logic -----------------------------------------------
    do_not_trade = False
    dnt_reasons: list[str] = []
    if (not is_crypto) and session_regime == "dead":
        do_not_trade = True
        dnt_reasons.append("forex_dead_session")
    # Volatility-extreme: informational warning only (per project decision —
    # do_not_trade by volatility will be enabled once macro_fetch.py feeds a
    # calendar table the orchestrator can cross-check).
    if (
        median_90d
        and not np.isnan(median_90d)
        and median_90d > 0
        and atr_pct_now > 3.0 * median_90d
    ):
        warnings.append(
            f"volatility_extreme:{atr_pct_now / median_90d:.2f}x_median"
        )

    summary = _build_summary(vol_regime, trend_regime, session_regime, do_not_trade)

    # ----- output assembled per SKILL.md ------------------------------------
    out: dict = {
        "pair": pair,
        "ts": last_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "volatility": {
            "regime": vol_regime,
            # SKILL.md shows atr_pct as e.g. 0.42 → percent units.
            "atr_pct": round(atr_pct_now * 100.0, 4),
            "atr_pct_median_90d": round(median_90d * 100.0, 4),
            "bb_width": round(float(bbw_series.iloc[-1]), 6),
        },
        "trend": {
            "regime": trend_regime,
            "adx": round(float(adx_series.iloc[-1]), 2),
            "ema20": round(float(ema20.iloc[-1]), 4),
            "ema50": round(float(ema50.iloc[-1]), 4),
            "ema200": round(float(ema200.iloc[-1]), 4),
            "price_vs_ema50": price_vs_ema50,
        },
        "session": {
            "regime": session_regime,
            "is_active_for_pair": is_active,
        },
        "summary": summary,
        "_meta": {
            "source": meta.get("source"),
            "is_crypto": is_crypto,
            "asof": asof,
            "candles_short": int(len(df_short)),
            "candles_long": int(len(df_long)),
            "indicators_engine": "manual",
        },
    }
    if do_not_trade:
        out["do_not_trade"] = True
        out["do_not_trade_reasons"] = dnt_reasons
    if warnings:
        out["warnings"] = warnings
    return out


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description="Regime detector (Phase 1)")
    ap.add_argument("--pair", required=True)
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--db-path", default="shared/db/historical.duckdb")
    ap.add_argument("--pairs-config", default="shared/config/pairs.yaml")
    ap.add_argument(
        "--asof",
        default=None,
        help="ISO timestamp (UTC); defaults to latest candle in DB. "
             "Used by backtest for deterministic replay.",
    )
    args = ap.parse_args()

    try:
        out = detect(
            pair=args.pair,
            interval=args.interval,
            db_path=Path(args.db_path),
            pairs_cfg_path=Path(args.pairs_config),
            asof=args.asof,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(
            json.dumps({"error": type(e).__name__, "detail": str(e)}, indent=2),
            file=sys.stderr,
        )
        sys.exit(2)

    # `error` key in the soft-error path: emit on stdout but exit non-zero
    # so shells/scripts can react.
    print(json.dumps(out, indent=2))
    if "error" in out:
        sys.exit(1)


if __name__ == "__main__":
    main()
