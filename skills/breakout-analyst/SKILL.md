---
name: breakout-analyst
description: Detect breakout setups on 15m timeframe — consolidation ranges that rupture with volume/momentum confirmation. Use whenever the user asks "is there a breakout setup on X", "scan for breakouts", or as part of the orchestrator's periodic signal pipeline. This is the primary analyst in Phase 1-3. Always reads regime from regime-detector before signaling — never signals against the regime's do_not_trade flag.
---

# Breakout Analyst

Detects and signals breakout setups. The unit of analysis is the 15m candle. The analyst answers a single question: *is there a valid breakout right now on this pair?*

## When to use

- Each new closed 15m candle (orchestrator triggers it)
- When the user asks explicitly for a breakout scan
- During backtest replay

Never invoke before:
1. `data-layer` has fresh OHLCV
2. `regime-detector` has classified the regime

## What is a valid breakout

See `references/breakout-playbook.md` for the full playbook. Summary:

1. **Range identification**: at least 8 consecutive candles where high-low spread is < 0.6 × ATR(14). The range high and low are the swing high/low within that window.
2. **Rupture**: a candle closes outside the range by at least 0.25 × ATR(14) (not just wicks).
3. **Volume confirmation**: rupture candle volume ≥ 1.4 × 20-candle average volume (crypto and XAU). For forex, OANDA volume is tick volume — use it as relative measure.
4. **Momentum confirmation**: RSI(14) crosses 55 (for long) or 45 (for short) on the rupture candle.
5. **No immediate reversal**: the candle after the rupture does not close back inside the range.

If 4 of 5 conditions met → low confidence. 5 of 5 → high confidence.

## Filter against regime

- If `trend.regime = "range"` and `volatility.regime = "low"` → favor breakouts (highest hit-rate).
- If `volatility.regime = "high"` → reduce confidence by 20% (more false breakouts).
- If `session.regime = "dead"` → do not signal.
- If `regime.do_not_trade = true` → do not signal.

## Entry, stop and target

Output proposes:
- **Entry**: market on close of rupture candle, OR limit at retest of range edge (configurable, default = retest).
- **Stop**: range opposite edge minus 0.2 × ATR(14) buffer.
- **Target**: range height projected from breakout point. Take partial at 1R, runner trailed by Chandelier(22, 3).

The risk-manager skill takes these levels and computes actual position size — the breakout-analyst never sizes positions itself.

## Output format

```json
{
  "skill": "breakout-analyst",
  "pair": "BTCUSDT",
  "ts": "2026-05-11T10:00:00Z",
  "signal": "long",
  "confidence": 78,
  "setup": "breakout",
  "levels": {
    "entry": 64520.0,
    "stop": 64180.0,
    "target_1R": 64860.0,
    "target_runner_initial": 65200.0
  },
  "reasoning": "8-candle range 64200-64480 ruptured on close with 1.7x avg volume and RSI crossing 56. Regime: medium-vol uptrend, overlap_lon_ny.",
  "inputs_snapshot": {
    "range_high": 64480, "range_low": 64200,
    "atr14": 280, "rsi14": 56.2,
    "rupture_volume_ratio": 1.7
  },
  "regime_used": {"volatility":"medium","trend":"up","session":"overlap_lon_ny"}
}
```

If no signal: emit `{"skill":"breakout-analyst", "signal":"none", "reason":"..."}`.

## Scripts

### `scripts/analyze.py` *(Phase 1 — not yet implemented)*

```bash
python skills/breakout-analyst/scripts/analyze.py --pair BTCUSDT --interval 15m
```

Reads OHLCV from DuckDB, applies the playbook, and emits the JSON above.
