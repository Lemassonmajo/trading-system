---
name: regime-detector
description: Classify the current market regime across three axes — volatility (low/medium/high), trend (up/down/range) and session (asia/london/ny/overlap/dead). Use whenever the user asks "what's the regime now", "is BTC trending or ranging", or before any analyst skill produces a signal. The regime determines which setups have priority and how the consensus engine weights signals. Always run regime-detector *after* data-layer and *before* any analyst.
---

# Regime Detector

Classifies current market conditions into a small set of regimes that downstream analysts use to filter signals. Outputs JSON only — no recommendations.

## When to use

- Before any analyst skill runs
- When the user asks about current market conditions
- Periodically inside the orchestrator (every candle close)

## Three axes

### 1. Volatility regime
Based on ATR(14) as % of price, compared to its 90-day median:
- `low`    : current ATR% < 0.7 × median
- `medium` : 0.7 × median ≤ ATR% ≤ 1.4 × median
- `high`   : ATR% > 1.4 × median

Also tracks Bollinger Band width(20, 2σ) as confirmation.

### 2. Trend regime
Based on ADX(14) and EMA alignment (20, 50, 200 on the operating timeframe):
- `up`     : ADX ≥ 20 and EMA20 > EMA50 > EMA200, price above EMA50
- `down`   : ADX ≥ 20 and EMA20 < EMA50 < EMA200, price below EMA50
- `range` : ADX < 20 or EMAs not aligned

### 3. Session regime (forex + XAU only)
- `asia`         : 00:00–08:00 UTC
- `london`       : 08:00–13:00 UTC
- `overlap_lon_ny` : 13:00–16:00 UTC (highest liquidity)
- `ny`           : 16:00–21:00 UTC
- `dead`         : 21:00–00:00 UTC (avoid trading)

For crypto, sessions matter less but still tracked because BTC correlates with US risk assets during NY hours.

## Output format

```json
{
  "pair": "BTCUSDT",
  "ts": "2026-05-11T10:00:00Z",
  "volatility": {
    "regime": "medium",
    "atr_pct": 0.42,
    "atr_pct_median_90d": 0.41,
    "bb_width": 0.018
  },
  "trend": {
    "regime": "up",
    "adx": 24.3,
    "ema20": 64320, "ema50": 63810, "ema200": 61200,
    "price_vs_ema50": "above"
  },
  "session": {
    "regime": "overlap_lon_ny",
    "is_active_for_pair": true
  },
  "summary": "medium-vol uptrend in overlap_lon_ny — favorable for breakout long"
}
```

## When *not* to signal

The regime detector can produce a `do_not_trade` flag when:
- Session is `dead` for forex/XAU pairs
- Major macro event in the next 30 minutes (NFP, FOMC, CPI — pulled from calendar)
- Volatility is extreme (> 3× median) suggesting news-driven chaos

Analysts must respect this flag.

## Scripts

### `scripts/detect.py` *(Phase 1 — not yet implemented)*

```bash
python skills/regime-detector/scripts/detect.py --pair BTCUSDT --interval 15m
```

Reads OHLCV from `shared/db/historical.duckdb` (filled by data-layer) and outputs the JSON above.

Dependencies: `pandas-ta` or `ta-lib` for indicators.
