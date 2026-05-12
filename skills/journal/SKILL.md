---
name: journal
description: Persistent SQLite-based trade journal that records every decision the trading system makes — entries, exits, reasoning snapshots, regime context, and outcomes. Use whenever the user asks "what trades did I take", "show me last week's trades", "how did the BTC breakout play out", or whenever any analyst skill produces a signal that needs to be logged. The journal is the only source of truth for postmortem and weight adjustment. Always log before acting.
---

# Trade Journal

Append-only SQLite journal for every trading decision. The journal is the substrate that makes the learning loop possible: without it, postmortem is impossible and consensus weights cannot be adjusted with evidence.

## When to use

- Logging a new signal (analyst produced it, with or without execution)
- Logging entry, stop hit, target hit, manual close, or expiry of a trade
- Querying history: "show me last week's trades", "all BTC trades in volatility regime high"
- Computing aggregate metrics (delegated to postmortem skill, which queries this)

## Schema

The journal lives in `shared/db/trades.db` (SQLite). Schema:

### Table `trades`
| column | type | notes |
|---|---|---|
| id | INTEGER PK | autoincrement |
| trade_uid | TEXT UNIQUE | `<pair>-<ts>-<setup>` deterministic id |
| pair | TEXT | BTCUSDT, EUR_USD, etc. |
| source | TEXT | binance, oanda |
| setup | TEXT | breakout, mean-reversion, momentum |
| direction | TEXT | long, short |
| status | TEXT | signal, entered, closed_win, closed_loss, closed_be, expired, cancelled |
| signal_ts | TIMESTAMP | when the signal was generated |
| entry_ts | TIMESTAMP NULL | when the entry filled |
| exit_ts | TIMESTAMP NULL | when the position closed |
| entry_price | REAL NULL | |
| exit_price | REAL NULL | |
| stop_price | REAL | initial stop |
| target_price | REAL | initial target |
| current_stop | REAL NULL | trailing stop current value |
| position_size | REAL | in base currency units |
| risk_pct | REAL | % of equity risked |
| r_multiple | REAL NULL | realized R (exit-entry)/(entry-stop) |
| pnl_pct | REAL NULL | % of equity |
| regime_snapshot | TEXT | JSON: volatility, trend, session |
| reasoning | TEXT | analyst rationale |
| inputs_snapshot | TEXT | JSON: indicator values at signal time |
| parent_trade_id | INTEGER NULL | for corrections / adjustments |
| created_at | TIMESTAMP | row insert ts |

### Table `equity_curve`
| column | type | notes |
|---|---|---|
| ts | TIMESTAMP PK | end of day or end of session |
| equity | REAL | account balance |
| drawdown_pct | REAL | from peak |
| open_positions | INTEGER | |
| source | TEXT | binance, oanda |

### Table `daily_state`
| column | type | notes |
|---|---|---|
| date | DATE PK | |
| daily_loss_pct | REAL | cumulative loss today |
| trades_today | INTEGER | |
| blocked | BOOLEAN | true if daily limit hit |

## Scripts

### `scripts/init_db.py`

Initialize an empty journal. Idempotent — safe to run on existing DB.

```bash
python skills/journal/scripts/init_db.py
```

### `scripts/log_trade.py`

Log a signal or update a trade. Two modes:

```bash
# New signal
python skills/journal/scripts/log_trade.py new \
  --pair BTCUSDT --setup breakout --direction long \
  --signal-ts "2026-05-11T10:00:00Z" \
  --entry-price 64500 --stop-price 64200 --target-price 65100 \
  --position-size 0.05 --risk-pct 0.5 \
  --regime '{"volatility":"medium","trend":"up","session":"london_ny"}' \
  --reasoning "15m range break 64200-64480 with vol confirmation, retest held" \
  --inputs '{"atr14":280,"adx":24,"bb_width":0.018}'

# Update existing trade
python skills/journal/scripts/log_trade.py update \
  --trade-uid BTCUSDT-2026-05-11T10:00:00Z-breakout \
  --status closed_win --exit-ts "2026-05-11T11:45:00Z" \
  --exit-price 65080 --r-multiple 1.93 --pnl-pct 0.96
```

### `scripts/query_history.py`

Read-only query interface. Returns JSON.

```bash
python skills/journal/scripts/query_history.py --since 7d --pair BTCUSDT
python skills/journal/scripts/query_history.py --since 30d --status closed_win
python skills/journal/scripts/query_history.py --metrics  # aggregated KPIs
```

## Hard rules

- **Append-only for closed trades**. Once a trade has `status` in `closed_*` or `expired`, never UPDATE its core fields. Corrections go as new rows linking via `parent_trade_id`.
- **Log every signal**, not only executed ones. Filtered signals are training data for the postmortem.
- **regime_snapshot and inputs_snapshot are mandatory**. The postmortem skill needs these to answer "did breakouts in high-volatility regimes work better than in low?".
