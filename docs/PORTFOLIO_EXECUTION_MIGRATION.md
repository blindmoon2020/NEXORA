# Portfolio and Paper Execution Migration — NEXORA 0.1.1

## Selected source patterns

- AURORA_PROJECT: risk contribution, order state transitions, duplicate fill detection, terminal-state enforcement, and reconciliation veto.
- aurora-quant-platform: covariance and crisis-correlation risk budgeting; its 707-test result is not NEXORA evidence.
- AURORA-CEO: event fingerprint/idempotency and provenance concepts. The source registry is in-memory and is not copied as durable infrastructure.
- AURORA-CAPITAL: portfolio and risk-analysis concepts were reviewed, but its simplified VaR and return claims were excluded from production logic. Suitability and behavioral profiling remain a separately validated, privacy-sensitive domain.

## Implemented NEXORA modules

- `src/nexora/portfolio/risk_budget.py`: strict input checks, sample covariance, portfolio volatility, marginal risk and risk contributions; optional crisis-correlation stress.
- `src/nexora/execution/orders.py`: immutable paper order and fill records, matching identity checks, monotonic timestamps, duplicate fill idempotency, overfill rejection and terminal-state enforcement.
- `src/nexora/execution/reconcile.py`: position and cash comparison with fail-closed reconciliation.

## Boundaries

These modules are analytical and paper-only. They do not connect to brokers, place orders, persist state, or represent a complete accounting ledger. Corporate actions, contract multipliers, FX conversion, fees, financing, partial-cancel semantics, and durable event replay require additional design and tests before any paper simulation can be considered institutionally complete.

## Acceptance

- CI must pass on the exact branch head.
- Independent review of covariance numerical stability and stress assumptions.
- Persistent append-only order/fill ledger and replay tests.
- Reconciliation expanded to currency, fees, financing, pending orders and immutable source evidence.
- No live execution route.
