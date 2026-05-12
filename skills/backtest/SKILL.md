---
name: backtest
description: Run historical backtests of the breakout setup (or any analyst) on OHLCV data stored in DuckDB. Use whenever the user asks "how would this have done last year", "backtest the breakout on BTC", or before promoting any setup to paper trading. Outputs metrics aligned with the journal schema so backtest and paper-trading results live in the same KPI space.
---

# Backtest

Replays historical data and simulates the full pipeline: regime → analyst → risk-manager → execution. Outputs the same metrics shape that postmortem produces, so results are directly comparable.

## When to use

- Before promoting any new setup or parameter change to paper trading
- When the user asks for performance estimates on a pair / timeframe / setup
- During weekly postmortem to compare paper trades vs backtest expectations on the same window

## Engine

Built on `vectorbt` for speed (it handles >100k bars in a second). Falls back to a pure-pandas loop for environments where vectorbt isn't installed.

The backtest does NOT use lookahead. Indicators are computed up to the candle being evaluated, and decisions are made on close. Execution happens on the next candle's open (slippage included).

## Inputs

- Pair(s) and interval (default 15m, matches operational timeframe)
- Date range (default: last 12 months)
- Setup (default: breakout)
- Risk parameters (loaded from `shared/config/risk.yaml`, same as live)
- Slippage and fees model:
  - Binance spot: 0.10% fee per side, 1 tick slippage on market orders
  - OANDA forex: 1 pip average spread for majors, 2 pips for XAU
  - Configurable in `shared/config/backtest.yaml`

## Outputs

```json
{
  "skill": "backtest",
  "pair": "BTCUSDT",
  "interval": "15m",
  "setup": "breakout",
  "period": "2025-05-11 to 2026-05-11",
  "trades": 142,
  "wins": 64,
  "losses": 70,
  "breakevens": 8,
  "win_rate": 0.45,
  "avg_r_multiple": 0.31,
  "expectancy_R": 0.31,
  "profit_factor": 1.43,
  "max_drawdown_pct": 4.8,
  "sharpe_daily": 1.1,
  "by_regime": {
    "medium_vol_up_trend":   {"trades": 48, "win_rate": 0.58, "avg_r": 0.62},
    "high_vol_range":        {"trades": 22, "win_rate": 0.32, "avg_r": -0.18}
  },
  "by_session": {
    "overlap_lon_ny": {"trades": 41, "win_rate": 0.56},
    "asia":           {"trades": 18, "win_rate": 0.28}
  },
  "trade_log_path": "shared/db/backtest_runs/BTCUSDT_15m_2025-05-11_to_2026-05-11.csv"
}
```

The `by_regime` and `by_session` breakdowns are essential: they tell you *when* the setup works and feed into the consensus weights.

## Hard rules

- **No lookahead**. Indicators read only past candles.
- **Same risk parameters as live**. Backtest must use the production `risk.yaml` to be comparable.
- **Same analyst code path as live**. Backtest must not have its own analyst implementation.
- Trade log per run saved as CSV for inspection.

## Scripts

### `scripts/run_backtest.py` *(Phase 1 — not yet implemented)*

```bash
python skills/backtest/scripts/run_backtest.py \
  --pair BTCUSDT --interval 15m \
  --from 2025-05-11 --to 2026-05-11 \
  --setup breakout
```
