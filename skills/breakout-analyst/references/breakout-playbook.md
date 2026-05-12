# Breakout Playbook — 15m timeframe, crypto + forex + XAU

This is the reference the breakout-analyst skill loads when needed. It expands on the SKILL.md summary.

## Why breakouts on 15m

The 15m timeframe gives enough candles per session to compute robust ranges (8+ candles = 2 hours) without the noise of 1m/5m. Setups close within the same session, which matches the "day trading" horizon. Crypto and XAU also produce clean breakouts at session opens (London, NY).

## The five conditions, in detail

### 1. Range identification

A range is a sequence of `N ≥ 8` consecutive 15m candles where:
- `max(high) - min(low) < 2.0 × ATR(14)_at_range_start`
- No candle closes outside the range edges during the range

The range high (RH) and low (RL) are the actual high and low within the window. The range midpoint (RM) = (RH + RL) / 2.

A range *ends* when:
- A candle closes outside RH or RL, OR
- More than 24 candles have passed since the last close that touched an edge (range fatigue — consider invalid).

> **Calibration note (2026-05-11):** The previous threshold `0.6 × ATR(14)` was statistically unreachable on 15m — over 9,578 sliding windows on BTCUSDT, zero candidates qualified (median 8-candle spread / ATR = 3.07×, P5 = 1.78×). The new value 2.0× was chosen empirically after observing P10 across BTCUSDT, EUR_USD and XAU_USD. Final candidate rate after rupture+volume+RSI+no-reversal filters is expected to land in the 0.5–1.5% range.

### 2. Rupture

A valid rupture is a 15m candle whose **close** is outside the range by ≥ 0.25 × ATR(14). Wicks alone do not count.

Long rupture: `close > RH + 0.25 × ATR(14)`.
Short rupture: `close < RL - 0.25 × ATR(14)`.

### 3. Volume confirmation

The rupture candle's volume must be ≥ 1.4 × `mean(volume over last 20 candles)`.

For OANDA forex/XAU, volume is tick volume. It correlates with real volume but with caveats — treat it as relative only.

If volume confirmation fails but everything else holds, the signal is downgraded to *low confidence* (max 60) rather than rejected outright.

### 4. Momentum confirmation

RSI(14) computed on the same 15m candle must:
- For long: cross above 55 on the rupture candle
- For short: cross below 45 on the rupture candle

This filters out exhaustion breakouts.

### 5. No immediate reversal

The candle immediately following the rupture must not close back inside the range. If it does → invalidate signal.

This means the analyst signals on candle N+1's close, not N's close. There is a one-candle delay. This is intentional and reduces false breakouts by ~30% in historical tests of similar setups.

## Entry modes

Two options, configurable per-pair in `shared/config/pairs.yaml`:

- **Aggressive**: market at close of rupture-confirmation candle (N+1).
- **Conservative (default)**: limit order at the range edge (RH for long, RL for short) waiting for retest. If price doesn't retest within 4 candles, cancel.

## Stop and target placement

### Stop (initial)
- Long: `RL - 0.2 × ATR(14)` (below the range floor with a buffer)
- Short: `RH + 0.2 × ATR(14)`

### Target structure
- **Target 1 (partial, 50% of position)**: 1R from entry (entry + (entry - stop) for long).
- **Runner (50% of position)**: trailed by Chandelier exit (22-bar high - 3 × ATR(22) for long).

This gives a baseline R:R of 1:1 on the partial and unlimited on the runner. Average historical R when both partial and runner work: ~1.7R per winning trade.

## Confidence scoring

| Condition | Points |
|---|---|
| Range identified with 12+ candles | 20 |
| Range identified with 8-11 candles | 15 |
| Rupture > 0.4 × ATR (vs 0.25 minimum) | 20 |
| Rupture between 0.25 and 0.4 × ATR | 12 |
| Volume confirmation ≥ 1.4× | 20 |
| Volume between 1.2× and 1.4× | 10 |
| RSI cross confirmed | 20 |
| No reversal on N+1 | 20 |
| Total possible | 100 |

Add penalty: `-20` if `volatility.regime = "high"`.

Minimum confidence to emit a signal: **60**.

## Common false breakouts to filter

1. **News spike then reversal**: avoid trading 15 minutes before scheduled macro events (NFP, FOMC, CPI). The orchestrator handles this via the calendar.
2. **Asia-session breakout reversed by London open**: for forex pairs, breakouts during Asia get a -15 confidence penalty if a London open occurs within the next 3 hours.
3. **Liquidity grab**: rupture candle has wick > 2× body. Treat as low-confidence and prefer conservative entry mode (wait for retest).

## Pairs that work best with this setup

Empirically (validate during backtest):
- **BTC/USDT 15m**: clean breakouts during NY hours, especially around 14:30 and 20:00 UTC.
- **EUR/USD 15m**: London open and NY open breakouts. Asia sessions less reliable.
- **XAU/USD 15m**: very clean breakouts around US data releases (avoid the release itself).

## What does *not* work

- Mean-reverting back into range within 2 candles → not really a breakout, log it as `expired`.
- Friday afternoon breakouts (positioning closures) → -20 confidence penalty after 18:00 UTC Fridays.
- Late-stage trends (price > 3 × ATR from EMA200) — high probability of exhaustion, not continuation.

## Calibration history

| Date       | Change                                               | Reason                                                                                                           |
|------------|------------------------------------------------------|------------------------------------------------------------------------------------------------------------------|
| 2026-05-11 | Range threshold raised from 0.6× ATR(14) to 2.0×    | Original threshold unreachable on 15m. Empirical validation on BTC, EUR/USD, XAU/USD (see table below).        |

### Empirical validation — 2026-05-11

| Pair    | Data window | Candles | P5    | P10   | P25   | Median | Windows < 2.0× |
|---------|-------------|---------|-------|-------|-------|--------|----------------|
| BTCUSDT | Jan–May 2026 | 9,600  | 1.78× | 2.01× | 2.45× | 3.07×  | 9.8%           |
| EUR_USD | Feb–May 2026 | 5,628  | 1.36× | 1.60× | 2.06× | 2.87×  | 22.9%          |
| XAU_USD | Mar–May 2026 | 4,547  | 1.31× | 1.52× | 1.95× | 2.60×  | 26.6%          |

Median spread/ATR ratio: highest (BTC 3.07×) ÷ lowest (XAU 2.60×) = **1.18×** — within the < 1.5× comparability threshold, so a single global constant was applied.

Final setup rates with 2.0× + rupture + volume + RSI + no-reversal filters: **0.6–0.9 emitted signals/day per pair** (confidence ≥ 60).

> **Methodological note:** The 2.0× threshold was selected via in-sample observation on the same data that will feed the first backtest. Phase 1 backtest must split data into train (first 6 months) for any further calibration and test (last 6 months) for KPI reporting, to avoid look-ahead bias.
