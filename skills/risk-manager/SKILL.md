---
name: risk-manager
description: Compute position size, stop levels, target levels and enforce daily loss limit for a trading signal. Use whenever an analyst produces a signal that needs to be sized, whenever a position needs its stop trailed, or whenever the orchestrator checks if the daily loss limit allows new trades. Reads risk parameters from shared/config/risk.yaml — never hardcoded. Always invoke before logging a signal as "entered" status.
---

# Risk Manager

The risk-manager is the gatekeeper between signals and execution. It does three things and only three things:

1. Translates a signal (entry, stop) into a concrete position size given current equity and risk budget.
2. Computes and updates trailing stops (Chandelier exit by default).
3. Enforces hard limits: daily loss limit, max concurrent trades, correlation limits.

## When to use

- Right after `breakout-analyst` (or any analyst) produces a signal, before logging it
- On every new closed candle for any open position (stop trailing)
- Before the orchestrator opens any new trade (daily limit check)

## Inputs

From `shared/config/risk.yaml`:
```yaml
risk_per_trade_pct: 0.5          # 0.5% of equity at risk per trade
max_concurrent_trades: 3
daily_loss_limit_pct: 1.5         # stop trading the day if -1.5% reached
max_drawdown_pct: 10              # halt system + manual review
min_r_reward: 1.5
correlation_limit:
  same_direction_correlated: 2     # max 2 long positions in BTC+ETH+SOL simultaneously
trailing:
  method: chandelier               # chandelier | atr_step | structural
  chandelier_period: 22
  chandelier_atr_mult: 3
```

From the signal:
- `pair`, `direction`, `entry`, `stop`, `target_1R`, `target_runner_initial`

From the journal (`shared/db/trades.db`):
- Current equity (last `equity_curve` row)
- Open positions count
- Daily state (today's loss, blocked flag)

## Outputs

### Sizing output
```json
{
  "skill": "risk-manager",
  "action": "size_trade",
  "pair": "BTCUSDT",
  "approved": true,
  "position_size": 0.0772,
  "position_value_usd": 4980,
  "risk_usd": 50,
  "risk_pct": 0.5,
  "stop_distance_atr": 1.22,
  "rr_partial": 1.0,
  "rr_target": 1.93,
  "rationale": "0.5% of $10,000 equity = $50 risk. Entry-stop distance = $340. Size = $50 / $340 = 0.147 BTC ≈ 0.0772 BTC after lot rounding."
}
```

### Rejection output
```json
{
  "skill": "risk-manager",
  "action": "size_trade",
  "pair": "BTCUSDT",
  "approved": false,
  "reason": "daily_loss_limit_hit",
  "details": {"daily_loss_pct": 1.52, "limit": 1.5}
}
```

Other rejection reasons: `max_concurrent_trades_reached`, `correlation_limit_breached`, `rr_below_minimum`, `equity_unknown`, `system_halted_max_drawdown`.

### Trailing stop output
```json
{
  "skill": "risk-manager",
  "action": "update_stop",
  "trade_uid": "BTCUSDT-2026-05-11T10:00:00Z-breakout",
  "previous_stop": 64180,
  "new_stop": 64720,
  "method": "chandelier_22_3",
  "rationale": "22-bar high 65380 - 3*ATR(660) = 64720, higher than previous stop"
}
```

## Hard rules

- **Never override the daily loss limit, even on a high-confidence signal.** Tomorrow is another day.
- **Stops can only move favorably.** A trailing stop never moves further from current price than its previous value.
- **Correlation check is per side.** Two long positions across BTC/ETH/SOL count as correlated. EUR/USD long + USD/JPY short also (both anti-USD).
- **Risk size always uses raw distance from entry to stop, not from current price to stop.** Even after stop trails, the original risk is what gets logged.

## Scripts

### `scripts/calculate.py` *(Phase 1 — partially implemented below)*

Three subcommands: `size`, `trail`, `check`.

```bash
# Compute size for a new signal
python skills/risk-manager/scripts/calculate.py size \
  --pair BTCUSDT --direction long \
  --entry 64520 --stop 64180 --target 64860 --equity 10000

# Trail stop for an open position
python skills/risk-manager/scripts/calculate.py trail \
  --trade-uid <uid> --current-candle-high 65380 --current-atr 220

# Pre-trade check (daily limit, correlation, etc.)
python skills/risk-manager/scripts/calculate.py check --pair BTCUSDT --direction long
```
