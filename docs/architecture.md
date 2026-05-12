# Architecture

## Decisiones clave

| Decisión | Elección | Por qué |
|---|---|---|
| Activos | Crypto + Forex + XAU | Mandato del usuario |
| Timeframe | 15m | Mandato del usuario; equilibrio señal/ruido |
| Setup primario | Breakout | Estructura cuantificable, R:R favorable, funciona bien en 15m |
| Brokers paper | Binance testnet + OANDA practice | Únicas opciones gratis con API real para nuestro universo |
| Lenguaje | Python 3.11+ | Ecosistema de TA y backtesting más maduro |
| Cache OHLCV | DuckDB | Embedded, rápido, sin servidor |
| Journal | SQLite | Embedded, transaccional, fácil de inspeccionar |
| Cross-cliente | SKILL.md open standard + .cursor/rules | Funciona en Claude Code, Cursor, Claude Desktop (MCP) |

## Pipeline de una decisión

```
                ┌──────────────────────────────────────┐
                │            shared/db                 │
                │  historical.duckdb │  trades.db      │
                └────────▲─────────────────▲───────────┘
                         │                 │
   ┌─────────────────────┴──┐         ┌────┴──────────────┐
   │      data-layer        │         │      journal      │
   │ binance/oanda/macro    │         │ append-only log   │
   │ /sentiment fetchers    │         │ + metrics queries │
   └────────────┬───────────┘         └────▲──────┬──────┘
                │                          │      │
                ▼                          │      ▼
   ┌────────────────────────┐              │  ┌──────────────────┐
   │   regime-detector      │              │  │   postmortem     │
   │ volatility/trend/      │              │  │ daily/weekly/    │
   │ session classification │              │  │ monthly          │
   └────────────┬───────────┘              │  │ + weight adjust  │
                │                          │  └──────────────────┘
                ▼                          │
   ┌────────────────────────┐              │
   │   breakout-analyst     │              │
   │ (or mean-reversion/    │──┐           │
   │  momentum in Phase 4)  │  │           │
   └────────────┬───────────┘  │           │
                │              │           │
                ▼              │           │
   ┌────────────────────────┐  │ logs all  │
   │     risk-manager       │  │ rejected  │
   │ size, trail, check     │──┤ signals   │
   └────────────┬───────────┘  │ too       │
                │              │           │
                ▼              │           │
   ┌────────────────────────┐  │           │
   │    execution-paper     │  │           │
   │ binance / oanda        │──┴───────────┘
   └────────────────────────┘
                │
                └─── orchestrator ties it all every 15m
                     during configured sessions
```

## Output schema universal

Every analyst (breakout, future mean-reversion, future momentum) returns:

```json
{
  "skill": "<analyst-name>",
  "pair": "BTCUSDT",
  "ts": "<iso>",
  "signal": "long | short | none",
  "confidence": 0-100,
  "setup": "breakout | mean-reversion | momentum",
  "levels": {"entry": ..., "stop": ..., "target_1R": ..., "target_runner_initial": ...},
  "reasoning": "human-readable",
  "inputs_snapshot": {<all indicator values used>},
  "regime_used": {<regime detector output>}
}
```

`regime_used` is mandatory because postmortem queries "did breakouts in regime X work better than in regime Y" — without the snapshot at decision time, we cannot reconstruct it.

## Gate criterion to real money

Defined in `shared/config/risk.yaml` and respected by the orchestrator. ALL must hold sustained over the window:

```yaml
gate_to_real_money:
  window_days: 28
  min_trades: 40
  min_profit_factor: 1.3
  max_drawdown_pct: 5
  required_consistency: weekly_positive_at_least_3_of_4_weeks
```

When the gate is passed, the system suggests microposiciones (5-10% of intended capital) for one further month before full-size operation. Even after that, the system never auto-executes on a live account — execution is a manual, deliberate act for the first 90 days post-gate.

## Cowork integration

Three concrete uses for Cowork once the system is paper-trading live:

1. **Scheduled orchestrator runs**: Cowork timer fires `python skills/orchestrator/scripts/run_session.py` every 15m during operating sessions, captures the JSON run log, and posts it to a known location.
2. **TradingView screenshot annex**: at every signal, Cowork opens TradingView with the pair, sets the 15m timeframe, marks the range and breakout level, and saves the screenshot to `shared/db/screenshots/<trade_uid>.png` as visual context attached to the journal entry.
3. **ForexFactory calendar scraping**: when the TradingEconomics free tier is insufficient, Cowork can pull the next 24 hours of macro events from ForexFactory and feed them to the regime-detector's `do_not_trade` logic.

What Cowork does **not** do: place trades. Trade placement uses the broker's API directly, always.

## Phase roadmap

### Phase 0 — Foundations (3-5 days) — **CURRENT**
- Repo structure, configs, .env.example
- data-layer fetchers working (Binance, OANDA, sentiment, macro)
- journal init + log + query working
- bootstrap script verifies connectivity end-to-end
- 30 days of 15m history downloaded

### Phase 1 — Analyst MVP (5-7 days)
- regime-detector implementation (ATR, ADX, EMAs, BB width, session classifier)
- breakout-analyst implementation (5-condition playbook, confidence scoring)
- risk-manager: full implementation (size + trail + check)
- backtest engine on historical 12 months
- First backtest report on BTCUSDT, EUR_USD, XAU_USD

### Phase 2 — Live paper loop (1-2 weeks)
- execution-paper: binance_paper.py and oanda_paper.py
- orchestrator: run_session.py wires the pipeline
- First week of live paper trading on the 3 pairs
- Daily reports generated

### Phase 3 — Learning loop (2 weeks)
- postmortem: daily_review.py, weekly_metrics.py, weight_adjuster.py
- Comparison: paper vs backtest deviation tracking
- First weight adjustment proposal at end of week 4

### Phase 4 — Expansion (post-gate)
- Add ETHUSDT, SOLUSDT, GBP_USD, USD_JPY
- Add mean-reversion-analyst
- Multi-timeframe filter (1h regime context for 15m execution)

### Phase 5 — MCP server
- Wrap all skills as MCP tools so Cursor, Claude Desktop and Claude Code all consume the same protocol
- Optional: lightweight web UI for journal browsing

## Anti-goals

Things we explicitly do NOT build:
- Auto-execution to real-money accounts
- High-frequency / scalping (sub-1m) — out of scope by design
- Signal service / public API — single-user system
- Tax reporting / accounting — that's the user's job with their broker statements
- Predictions of price direction outside the setup framework — the system only signals what its playbook recognizes

## Deferred decisions

Things evaluated and consciously postponed. Each entry includes the signal that should trigger a re-evaluation, so we don't forget *why* it was deferred.

### Knowledge graph over the codebase (graphify and similar)
- **Decision**: not integrated yet.
- **Why**: in Phase 0-3 the repo fits in working memory (9 skills, ~15 scripts, 3 YAML configs). The cognitive cost of maintaining an extra index outweighs the benefit while the codebase is this small.
- **When to revisit**: Phase 4 (7 pairs + second analyst + multi-timeframe + MCP server). Concrete trigger: when questions like "who depends on `pairs.yaml`?" or "what breaks if I change the signature of `detect()`?" stop being instantly answerable from memory.
- **Stack if adopted**: `graphify` over the repo, or a lightweight `tree-sitter` + `networkx` setup persisted under `shared/db/`.

### Graph-shaped analytics over the trade journal
- **Decision**: not implemented in postmortem until N ≥ ~100 closed trades.
- **Why**: pivot tables in pandas + SQL on `trades.db` resolve ~80% of postmortem questions cleanly. Below ~100 trades, interactions of 3+ factors (e.g. `volatility × session × previous_trade_outcome`) are statistically dominated by noise — a graph would surface artifacts, not signal.
- **When to revisit**: post-gate, when enough real (paper or micro-live) trades have accumulated AND pivot tables start to feel cramped for higher-order interactions. Typical first sign: the analyst keeps writing 3-way GROUP BYs and squinting at sparse cells.
- **How to prepare in Phase 3**: when implementing `postmortem/scripts/daily_review.py` and `weekly_metrics.py`, separate "what is being asked" (the metric) from "how trades are modeled underneath" (pivot vs graph). A thin query layer means we can swap the backend without rewriting the postmortem reports.
- **Stack candidates**: `networkx` with persistence in the existing journal SQLite (no new dependency), or `kuzu` (embedded graph DB, same operational profile as DuckDB). Avoid Neo4j / external services — single-user system, no reason to take on a server.
