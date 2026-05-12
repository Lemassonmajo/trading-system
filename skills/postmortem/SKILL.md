---
name: postmortem
description: Daily, weekly and monthly review of trading performance. Use whenever the user asks "how did the system do this week", "what's working and what isn't", "show me the daily review", or whenever the orchestrator triggers an end-of-day or end-of-week review. Postmortem is what closes the learning loop — without it, the system never improves.
---

# Postmortem

The postmortem skill is the learning loop. Without it, this is a dashboard, not a system. With it, the consensus weights and the playbook adjust based on what actually worked.

Three cadences:

## 1. Daily review (end of operating session)

Triggered by orchestrator at end of NY session (21:00 UTC for forex, optional for crypto). Outputs a Markdown report and a JSON summary.

Contents:
- Trades opened, closed, breakevens
- P&L in % and R
- Regime classification per trade vs outcome (did breakouts in medium-vol trends win as expected?)
- Sessions hit / missed
- Any rejected signals with reasons
- One-liner of the day

## 2. Weekly metrics (Sunday evening)

Aggregated KPIs over the trailing 7 days:
- Win rate, profit factor, expectancy, max drawdown
- Breakdown by pair, by setup, by regime, by session
- Trend vs prior weeks (improving / stable / degrading)
- Outliers to investigate manually

## 3. Monthly weight adjustment (first Sunday)

This is the key feedback step. Reviews trailing 30 days of trades:

1. Compute win rate and avg R by regime + setup combination.
2. For each (setup, regime) cell, compare to historical baseline.
3. Suggest weight changes in `consensus_weights.yaml`:
   - Boost +10% if a cell consistently outperforms baseline by >20% over 30+ trades.
   - Cut -10% if a cell underperforms by >20% with 20+ trades.
   - Hold otherwise.
4. **Output is a suggestion, not an automatic change.** User reviews and approves.

## Hard rules

- **Never auto-apply weight changes** without user approval at this stage. Save to `consensus_weights` table with `effective_from = NULL` until user marks approved.
- **Honest accounting**. If the system had a bad day, the daily review says so plainly.
- **No survivor bias**. Include cancelled and expired signals, not just executed trades.
- **Compare backtest vs paper**. If paper performance diverges from backtest expectations by >2 standard deviations, flag for investigation.

## Outputs

### Daily review (Markdown)
```markdown
# Daily Review — 2026-05-11

**P&L**: -0.32% (-0.64 R across 2 trades)
**Trades**: 2 closed (1 win, 1 loss), 1 expired
**Daily limit**: not triggered (used 0.32 of 1.5)

## Trades
- BTC/USDT breakout long → +1.93 R (target hit on first push)
- EUR/USD breakout short → -1.0 R (clean stop)

## Rejected signals
- XAU/USD breakout long → rejected: rr_below_minimum (1.21 < 1.5)

## Notable
- Both session breakouts on overlap_lon_ny as expected
- 1 false breakout at Asia close on GBP/USD, filtered by playbook

## Tomorrow
- Watch CPI release 12:30 UTC — block trades 12:15-13:00
```

### Weekly KPIs (JSON)
Same shape as `journal/scripts/query_history.py --metrics`, with additional time-series trend.

## Scripts (Phase 3 — placeholders)

```
scripts/
├── daily_review.py     # generates Markdown + JSON
├── weekly_metrics.py   # aggregates the week
└── weight_adjuster.py  # proposes consensus weight changes
```
