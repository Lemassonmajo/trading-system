#!/usr/bin/env python3
"""
Breakout analyst — Phase 1 implementation.

Reads OHLCV from DuckDB, applies the 5-condition breakout playbook
(references/breakout-playbook.md), and emits the signal JSON per SKILL.md.

Exports the pure function

    analyze(pair, interval, db_path, pairs_cfg_path, asof=None, regime_data=None) -> dict

so that backtest can import and reuse the same code path.  The `asof`
argument enables deterministic backtest replay.  If `regime_data` is None
the function calls regime-detector's detect() directly — no subprocess.

Error conventions (match detect.py):
  soft error → stdout with 'error' key, exit 1
  hard error → stderr JSON, exit 2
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

# --------------------------------------------------------------------------- #
# Bootstrap: make regime-detector importable without a package install        #
# --------------------------------------------------------------------------- #

_THIS_FILE = Path(__file__).resolve()
_TRADING_ROOT = _THIS_FILE.parents[3]   # trading-system/
_REGIME_SCRIPTS = _TRADING_ROOT / "skills" / "regime-detector" / "scripts"
if str(_REGIME_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_REGIME_SCRIPTS))

from detect import (  # noqa: E402
    detect,
    compute_atr,
    _wilder_smoothing,
    _load_pairs_cfg,
    _pair_meta,
    _is_crypto,
    _load_candles,
    _normalize_ts,
)

try:
    import duckdb
except ImportError:
    duckdb = None


# --------------------------------------------------------------------------- #
# RSI — not in detect.py                                                      #
# --------------------------------------------------------------------------- #

def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """RSI with Wilder smoothing (same engine as ATR/ADX in detect.py)."""
    delta = close.astype(float).diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = _wilder_smoothing(gain, period)
    avg_loss = _wilder_smoothing(loss, period)
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


# --------------------------------------------------------------------------- #
# Range + rupture detection (conditions 1, 2, 5)                              #
# --------------------------------------------------------------------------- #

RANGE_ATR_MULTIPLE = 2.0   # calibrated 2026-05-11; see breakout-playbook.md § Calibration history
_MAX_RANGE_CANDLES = 24    # range fatigue limit per playbook


def find_breakout_setup(
    df: pd.DataFrame,
    atr_series: pd.Series,
) -> Optional[dict]:
    """
    Identifies a consolidation range + rupture + no-reversal at the tail of df
    (df is sorted ascending).

    Layout assumed:
      df.iloc[-1]  = candle N+1  — confirmation (must not reverse into range)
      df.iloc[-2]  = candle N    — rupture candidate
      df.iloc[-3..] = range candles (≥8 required)

    Returns a dict with setup details, or None if no valid setup.
    """
    n = len(df)
    if n < 12:  # absolute minimum: 8 range + 1 rupture + 1 confirm + 2 warmup
        return None

    rupture_idx = n - 2
    confirm_idx = n - 1

    atr_rupture = float(atr_series.iloc[rupture_idx])
    if np.isnan(atr_rupture) or atr_rupture <= 0:
        return None

    # --- Build range by extending backwards from the candle before rupture ---
    range_high = -np.inf
    range_low = np.inf
    range_len = 0

    # Walk back at most _MAX_RANGE_CANDLES candles before the rupture candle.
    # At each step the ATR at that (earliest) candle is used as "ATR at range start"
    # per the playbook definition.
    stop_at = max(rupture_idx - 1 - _MAX_RANGE_CANDLES, -1)
    for i in range(rupture_idx - 1, stop_at, -1):
        new_rh = max(range_high, float(df["h"].iloc[i]))
        new_rl = min(range_low, float(df["l"].iloc[i]))

        atr_start = float(atr_series.iloc[i])
        if np.isnan(atr_start) or atr_start <= 0:
            break

        # Range-width condition: spread must stay below RANGE_ATR_MULTIPLE × ATR at range start
        if new_rh - new_rl >= RANGE_ATR_MULTIPLE * atr_start:
            break

        range_high = new_rh
        range_low = new_rl
        range_len += 1

    if range_len < 8:
        return None

    # --- Condition 2: rupture close must clear the range edge by 0.25 × ATR ---
    rupture_close = float(df["c"].iloc[rupture_idx])

    if rupture_close > range_high + 0.25 * atr_rupture:
        direction = "long"
    elif rupture_close < range_low - 0.25 * atr_rupture:
        direction = "short"
    else:
        return None

    rupture_atr_ratio = (
        abs(rupture_close - (range_high if direction == "long" else range_low))
        / atr_rupture
    )

    # --- Condition 5: N+1 must not close back inside the range ---------------
    confirm_close = float(df["c"].iloc[confirm_idx])
    if direction == "long" and confirm_close < range_high:
        return None
    if direction == "short" and confirm_close > range_low:
        return None

    return {
        "direction": direction,
        "range_high": range_high,
        "range_low": range_low,
        "range_len": range_len,
        "atr_rupture": atr_rupture,
        "rupture_atr_ratio": rupture_atr_ratio,
        "rupture_close": rupture_close,
        "rupture_idx": rupture_idx,
        "confirm_close": confirm_close,
    }


# --------------------------------------------------------------------------- #
# Confidence scoring — exact table from breakout-playbook.md                  #
# --------------------------------------------------------------------------- #

def score_confidence(
    range_len: int,
    rupture_atr_ratio: float,
    vol_ratio: float,
    rsi_crossed: bool,
    vol_regime: str,
    is_crypto: bool,
    rupture_ts: datetime,
    session_regime: str,
) -> Tuple[int, list]:
    """
    Scoring table (breakout-playbook.md):

    Range 12+ candles              → +20
    Range 8-11 candles             → +15
    Rupture > 0.4 × ATR            → +20
    Rupture 0.25–0.4 × ATR         → +12
    Volume ≥ 1.4×                  → +20
    Volume 1.2–1.4×                → +10
    RSI cross confirmed            → +20
    No reversal on N+1             → +20  (always true when setup found)
    -----------------------------------------------
    Total possible                   100

    Penalty: high volatility regime  → -20
    Penalty: asia-session forex,
             London open ≤3h away   → -15
    Penalty: Friday after 18:00 UTC  → -20
    """
    score = 0
    penalties: list = []

    # Range length
    if range_len >= 12:
        score += 20
    else:
        score += 15

    # Rupture magnitude
    if rupture_atr_ratio > 0.4:
        score += 20
    else:
        score += 12

    # Volume
    if vol_ratio >= 1.4:
        score += 20
    elif vol_ratio >= 1.2:
        score += 10

    # RSI cross
    if rsi_crossed:
        score += 20

    # No reversal — always true when find_breakout_setup returns a result
    score += 20

    # --- Penalties ---
    if vol_regime == "high":
        score -= 20
        penalties.append("high_volatility:-20")

    hour_utc = rupture_ts.astimezone(timezone.utc).hour
    weekday = rupture_ts.astimezone(timezone.utc).weekday()  # Monday=0, Friday=4

    # Asia pre-London penalty (forex/XAU only)
    if not is_crypto and session_regime == "asia":
        hours_to_london = 8 - hour_utc
        if 0 < hours_to_london <= 3:
            score -= 15
            penalties.append("asia_prebreak_london_risk:-15")

    # Friday afternoon
    if weekday == 4 and hour_utc >= 18:
        score -= 20
        penalties.append("friday_afternoon:-20")

    return score, penalties


# --------------------------------------------------------------------------- #
# Entry, stop, and target levels (breakout-playbook.md)                       #
# --------------------------------------------------------------------------- #

def compute_levels(
    direction: str,
    range_high: float,
    range_low: float,
    atr14: float,
    entry_mode: str,
    confirm_close: float,
) -> dict:
    range_height = range_high - range_low

    if direction == "long":
        stop = range_low - 0.2 * atr14
        entry = confirm_close if entry_mode == "aggressive" else range_high
        risk = entry - stop
        target_1r = entry + risk
        target_runner = entry + range_height
    else:
        stop = range_high + 0.2 * atr14
        entry = confirm_close if entry_mode == "aggressive" else range_low
        risk = stop - entry
        target_1r = entry - risk
        target_runner = entry - range_height

    return {
        "entry": round(entry, 8),
        "stop": round(stop, 8),
        "target_1R": round(target_1r, 8),
        "target_runner_initial": round(target_runner, 8),
    }


# --------------------------------------------------------------------------- #
# Liquidity grab filter (breakout-playbook.md § Common false breakouts)       #
# --------------------------------------------------------------------------- #

def _is_liquidity_grab(df: pd.DataFrame, rupture_idx: int) -> bool:
    """Wick > 2× body on the rupture candle signals a suspected liquidity grab."""
    c = df.iloc[rupture_idx]
    body = abs(float(c["c"]) - float(c["o"]))
    wick = float(c["h"]) - float(c["l"]) - body
    if body <= 0:
        return False
    return wick > 2.0 * body


# --------------------------------------------------------------------------- #
# Public entry point                                                           #
# --------------------------------------------------------------------------- #

_CANDLE_LIMIT = 300  # warm-up for ATR(14) / RSI(14) + up to 24-candle range


def analyze(
    pair: str,
    interval: str,
    db_path: Path,
    pairs_cfg_path: Path,
    asof: Optional[str] = None,
    regime_data: Optional[dict] = None,
) -> dict:
    """Pure function — returns the JSON-serializable dict per SKILL.md.

    Raises ValueError / FileNotFoundError / RuntimeError on hard errors.
    Returns a dict with 'error' key for soft errors (caller should exit 1).
    """
    if duckdb is None:
        raise RuntimeError("duckdb not installed (pip install duckdb)")
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB not found at {db_path}")

    pairs_cfg = _load_pairs_cfg(Path(pairs_cfg_path))
    meta = _pair_meta(pair, pairs_cfg)
    is_crypto = _is_crypto(meta)
    entry_mode = meta.get("entry_mode", "conservative")

    # ------------------------------------------------------------------ #
    # 1. Regime — import and call detect() if not supplied                #
    # ------------------------------------------------------------------ #
    if regime_data is None:
        regime_data = detect(
            pair=pair,
            interval=interval,
            db_path=db_path,
            pairs_cfg_path=Path(pairs_cfg_path),
            asof=asof,
        )

    if "error" in regime_data:
        return {
            "skill": "breakout-analyst",
            "pair": pair,
            "signal": "none",
            "reason": f"regime_error:{regime_data['error']}",
        }

    vol_regime = regime_data["volatility"]["regime"]
    trend_regime = regime_data["trend"]["regime"]
    session_regime = regime_data["session"]["regime"]

    if regime_data.get("do_not_trade", False):
        reasons = regime_data.get("do_not_trade_reasons", [])
        return {
            "skill": "breakout-analyst",
            "pair": pair,
            "signal": "none",
            "reason": f"do_not_trade:{','.join(reasons)}",
        }

    if session_regime == "dead":
        return {
            "skill": "breakout-analyst",
            "pair": pair,
            "signal": "none",
            "reason": "dead_session",
        }

    # ------------------------------------------------------------------ #
    # 2. Load candle data                                                  #
    # ------------------------------------------------------------------ #
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        df = _load_candles(conn, pair, interval, asof, _CANDLE_LIMIT)
    finally:
        conn.close()

    if len(df) < 50:
        return {
            "skill": "breakout-analyst",
            "pair": pair,
            "signal": "none",
            "error": "insufficient_data",
            "have": int(len(df)),
            "need": 50,
        }

    # ------------------------------------------------------------------ #
    # 3. Indicators                                                        #
    # ------------------------------------------------------------------ #
    atr_series = compute_atr(df, 14)
    rsi_series = compute_rsi(df["c"], 14)

    # ------------------------------------------------------------------ #
    # 4. Conditions 1, 2, 5 — range identification + rupture + no-reversal
    # ------------------------------------------------------------------ #
    setup = find_breakout_setup(df, atr_series)
    if setup is None:
        return {
            "skill": "breakout-analyst",
            "pair": pair,
            "signal": "none",
            "reason": "no_valid_breakout_setup",
        }

    direction = setup["direction"]
    range_high = setup["range_high"]
    range_low = setup["range_low"]
    range_len = setup["range_len"]
    atr14 = setup["atr_rupture"]
    rupture_atr_ratio = setup["rupture_atr_ratio"]
    rupture_idx = setup["rupture_idx"]
    confirm_close = setup["confirm_close"]

    # ------------------------------------------------------------------ #
    # 5. Condition 3 — volume confirmation                                #
    # ------------------------------------------------------------------ #
    rupture_vol = float(df["v"].iloc[rupture_idx])
    vol_window = df["v"].iloc[max(0, rupture_idx - 20):rupture_idx]
    avg_vol = float(vol_window.mean()) if len(vol_window) > 0 else 0.0
    vol_ratio = rupture_vol / avg_vol if avg_vol > 0 else 0.0

    # ------------------------------------------------------------------ #
    # 6. Condition 4 — RSI cross                                          #
    # ------------------------------------------------------------------ #
    rsi_rupture = float(rsi_series.iloc[rupture_idx])
    rsi_prev = (
        float(rsi_series.iloc[rupture_idx - 1]) if rupture_idx > 0 else float("nan")
    )
    if direction == "long":
        rsi_crossed = rsi_rupture >= 55 and (np.isnan(rsi_prev) or rsi_prev < 55)
    else:
        rsi_crossed = rsi_rupture <= 45 and (np.isnan(rsi_prev) or rsi_prev > 45)

    # ------------------------------------------------------------------ #
    # 7. Confidence scoring                                               #
    # ------------------------------------------------------------------ #
    rupture_ts = _normalize_ts(df["ts"].iloc[rupture_idx])
    confidence, penalties = score_confidence(
        range_len=range_len,
        rupture_atr_ratio=rupture_atr_ratio,
        vol_ratio=vol_ratio,
        rsi_crossed=rsi_crossed,
        vol_regime=vol_regime,
        is_crypto=is_crypto,
        rupture_ts=rupture_ts,
        session_regime=session_regime,
    )

    # Liquidity grab: force conservative entry regardless of pairs.yaml
    liquidity_grab = _is_liquidity_grab(df, rupture_idx)
    if liquidity_grab:
        entry_mode = "conservative"

    if confidence < 60:
        return {
            "skill": "breakout-analyst",
            "pair": pair,
            "signal": "none",
            "reason": f"confidence_below_threshold:{confidence}",
            "debug": {
                "range_len": range_len,
                "rupture_atr_ratio": round(rupture_atr_ratio, 4),
                "vol_ratio": round(vol_ratio, 4),
                "rsi14": round(rsi_rupture, 2),
                "rsi_crossed": rsi_crossed,
                "penalties": penalties,
                "confidence": confidence,
            },
        }

    # ------------------------------------------------------------------ #
    # 8. Levels                                                           #
    # ------------------------------------------------------------------ #
    levels = compute_levels(
        direction=direction,
        range_high=range_high,
        range_low=range_low,
        atr14=atr14,
        entry_mode=entry_mode,
        confirm_close=confirm_close,
    )

    # ------------------------------------------------------------------ #
    # 9. Assemble output (exact shape per SKILL.md)                       #
    # ------------------------------------------------------------------ #
    conditions_met = sum([
        True,                 # 1: range (already passed)
        True,                 # 2: rupture (already passed)
        vol_ratio >= 1.4,     # 3: volume
        rsi_crossed,          # 4: RSI
        True,                 # 5: no reversal (already passed)
    ])

    confirm_ts = _normalize_ts(df["ts"].iloc[-1])

    parts = [
        f"{range_len}-candle range {range_low:.4g}-{range_high:.4g}",
        f"ruptured on close with {vol_ratio:.2f}x avg volume",
        f"RSI {'crossed' if rsi_crossed else 'at'} {rsi_rupture:.1f}",
        f"Regime: {vol_regime}-vol {trend_regime}, {session_regime}",
    ]
    if liquidity_grab:
        parts.append("liquidity_grab_detected:conservative_entry_forced")
    if penalties:
        parts.append(f"penalties:{','.join(penalties)}")

    return {
        "skill": "breakout-analyst",
        "pair": pair,
        "ts": confirm_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "signal": direction,
        "confidence": confidence,
        "setup": "breakout",
        "entry_mode": entry_mode,
        "levels": levels,
        "reasoning": ". ".join(parts) + ".",
        "inputs_snapshot": {
            "range_high": round(range_high, 8),
            "range_low": round(range_low, 8),
            "range_len": range_len,
            "atr14": round(atr14, 8),
            "rsi14": round(rsi_rupture, 2),
            "rupture_volume_ratio": round(vol_ratio, 4),
            "rupture_atr_ratio": round(rupture_atr_ratio, 4),
            "rsi_crossed": rsi_crossed,
            "conditions_met": conditions_met,
            "liquidity_grab": liquidity_grab,
            "penalties": penalties,
        },
        "regime_used": {
            "volatility": vol_regime,
            "trend": trend_regime,
            "session": session_regime,
        },
    }


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description="Breakout analyst (Phase 1)")
    ap.add_argument("--pair", required=True)
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--db-path", default="shared/db/historical.duckdb")
    ap.add_argument("--pairs-config", default="shared/config/pairs.yaml")
    ap.add_argument(
        "--regime-file",
        default=None,
        help="Path to pre-computed regime JSON from regime-detector. "
             "If omitted, detect() is called directly with the same "
             "--pair/--interval/--asof.",
    )
    ap.add_argument(
        "--asof",
        default=None,
        help="ISO timestamp (UTC); defaults to latest candle in DB. "
             "Used by backtest for deterministic replay.",
    )
    args = ap.parse_args()

    regime_data = None
    if args.regime_file:
        try:
            regime_data = json.loads(Path(args.regime_file).read_text())
        except (OSError, json.JSONDecodeError) as e:
            print(
                json.dumps({"error": "regime_file_load_error", "detail": str(e)}, indent=2),
                file=sys.stderr,
            )
            sys.exit(2)

    try:
        out = analyze(
            pair=args.pair,
            interval=args.interval,
            db_path=Path(args.db_path),
            pairs_cfg_path=Path(args.pairs_config),
            asof=args.asof,
            regime_data=regime_data,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(
            json.dumps({"error": type(e).__name__, "detail": str(e)}, indent=2),
            file=sys.stderr,
        )
        sys.exit(2)

    print(json.dumps(out, indent=2))
    if "error" in out:
        sys.exit(1)


if __name__ == "__main__":
    main()
