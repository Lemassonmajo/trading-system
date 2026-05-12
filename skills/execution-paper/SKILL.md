---
name: execution-paper
description: Execute paper trades on Binance testnet (crypto) and OANDA practice account (forex/XAU). Use whenever the user wants to "send the signal to paper", "open the trade in paper account", or whenever the orchestrator decides to act on a signal that passed risk-manager. NEVER touches real-money accounts — that is a manual decision after passing the gate criteria.
---

# Execution (Paper Trading)

The execution layer between an approved signal and a broker account. **Paper trading only.** Real-money execution is intentionally out of scope until the gate criteria in `docs/architecture.md` are met.

## When to use

- After `risk-manager` returns `approved: true` for a signal
- When manually opening a paper trade via CLI for testing
- When the orchestrator runs the full pipeline

## Two brokers, two endpoints

### Binance testnet (crypto)
- Spot: `https://testnet.binance.vision`
- Futures: `https://testnet.binancefuture.com`
- API key + secret created at the testnet portal, separate from real account.
- Free, resets occasionally. Realistic enough for system validation.

### OANDA practice (forex + XAU)
- Same SDK as live: `https://api-fxpractice.oanda.com/v3`
- Demo account never expires
- Realistic spreads and slippage

## Order types used

- **Entry**: market on close (aggressive) or limit at retest (conservative). Default = limit.
- **Stop loss**: stop-market order placed on entry confirmation.
- **Target partial**: limit at target_1R for 50% of size.
- **Runner**: managed by `risk-manager trail` updating the stop, no fixed target.

OCO (one-cancels-the-other) is used where supported (Binance spot supports it). On OANDA, stop and take-profit are attached to the position natively.

## Outputs

Every action emits JSON and logs to the journal automatically.

```json
{
  "skill": "execution-paper",
  "action": "open",
  "broker": "binance_testnet",
  "trade_uid": "BTCUSDT-2026-05-11T10:00:00Z-breakout",
  "status": "entered",
  "fills": [
    {"side": "buy", "size": 0.0772, "price": 64520.0, "ts": "2026-05-11T10:01:12Z"}
  ],
  "stop_order_id": "abc123",
  "target_order_id": "def456"
}
```

## Hard rules

- The execution skill **never sizes positions**. It receives the size from risk-manager. If size is missing → reject.
- The execution skill **never decides whether to trade**. That decision came from analyst + risk-manager.
- Every order placed → journal entry update via `journal/scripts/log_trade.py update`.
- On any API error, log to journal with `status = cancelled` and reason. Never retry silently.

## Scripts (Phase 2 — not yet implemented)

```
scripts/
├── binance_paper.py    # spot + futures testnet via python-binance
└── oanda_paper.py      # via oandapyV20
```

Sketch dependencies:
- `python-binance` (Binance spot/futures testnet support built-in)
- `oandapyV20` (OANDA's official Python SDK)

Both libraries expose order placement, account state, and order status polling. The scripts should be idempotent on retries (use `clientOrderId` for Binance, request_id for OANDA).
