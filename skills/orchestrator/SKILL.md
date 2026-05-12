---
name: orchestrator
description: Run the full trading pipeline on a schedule. Use whenever the user asks "run the system now", "scan all pairs", "execute one full cycle", or whenever paper trading is active. The orchestrator wires data-layer → regime-detector → breakout-analyst → risk-manager → execution-paper → journal in the correct order with the correct guards.
---

# Orchestrator

The orchestrator runs the full pipeline. It exists so the user (or a cron / Cowork trigger) can invoke a single command and the entire flow runs in order with proper error handling.

## When to use

- Manually: user types "run the system now" or runs the script ad-hoc
- Scheduled: cron / systemd timer every 15m during active sessions
- Backtest replay: replays the orchestrator step-by-step across history

## Pipeline

For each `pair` in `shared/config/pairs.yaml`:

1. **Fetch** latest candle via `data-layer/scripts/binance_fetch.py` or `oanda_fetch.py` (incremental — only the missing window).
2. **Regime** via `regime-detector/scripts/detect.py`. If `do_not_trade` → skip pair.
3. **Analyst** via `breakout-analyst/scripts/analyze.py`. If `signal == "none"` → log "no signal" reason and skip.
4. **Risk check** via `risk-manager/scripts/calculate.py check`. If rejected → log rejection, skip.
5. **Sizing** via `risk-manager/scripts/calculate.py size`. If rejected → log rejection, skip.
6. **Log signal** via `journal/scripts/log_trade.py new` with status `signal`.
7. **Execute paper** via `execution-paper` (if paper mode active). On fill, update journal to `entered`.
8. **Update existing positions**: for any open trade on this pair, recompute trailing stop via `risk-manager/scripts/calculate.py trail`. If stop / target hit on the latest candle, close via execution-paper and update journal.

At end of day (configurable), trigger `postmortem/scripts/daily_review.py`.

## Idempotency

The orchestrator can be run multiple times per candle without side effects:
- Data fetching is upsert (no dupes)
- Signal logging uses deterministic `trade_uid = <pair>-<signal_ts>-<setup>` and is unique-constrained
- Execution checks for existing open position before placing new order

## Outputs

A run log per cycle, as JSON to stdout:

```json
{
  "skill": "orchestrator",
  "cycle_ts": "2026-05-11T10:00:00Z",
  "pairs": [
    {"pair": "BTCUSDT", "regime": "medium_vol_up_trend", "signal": "long", "executed": true, "trade_uid": "..."},
    {"pair": "EUR_USD",  "regime": "low_vol_range",      "signal": "none", "executed": false},
    {"pair": "XAU_USD",  "regime": "do_not_trade",       "signal": "blocked", "executed": false, "reason": "NFP in 20 minutes"}
  ],
  "open_positions_updated": 1,
  "errors": []
}
```

## Hard rules

- **Stop on first hard error**, log it, and surface clearly. Do not silently continue if data fetch fails on a pair — log the failure and move to the next pair.
- **Respect daily limit before everything else**. First check in each cycle: is the daily limit blocked? If yes, no new entries (existing positions still get managed).
- **Cowork compatibility**: the orchestrator can be invoked from a Cowork automation that runs every 15m during active sessions and posts the run log to a fixed location.

## Scripts (Phase 2 — placeholder)

### `scripts/run_session.py`

```bash
python skills/orchestrator/scripts/run_session.py
python skills/orchestrator/scripts/run_session.py --pair BTCUSDT  # single pair
python skills/orchestrator/scripts/run_session.py --paper false   # signal-only, no execution
```
