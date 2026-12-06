# NEXORA — End-to-End Data → Decision → Paper Accounting
Version: 0.2.0  
Status: Engineering specification; implementation gaps explicitly tracked.

## 1. Required sequence

```text
Customer / Tenant
  -> Identity & Access + KYC/KYB status
  -> Consent, purpose and data-access policy
  -> Investor suitability + behavioral profile
  -> Mandate / investment constraints
  -> Data Gateway (licensed providers)
  -> Raw observation archive + provenance
  -> Quality / freshness / entitlement gate
  -> Technical + fundamental + macro research
  -> Portfolio construction
  -> Independent Risk Gate
  -> Human review / approval
  -> Paper Order
  -> Paper Fill
  -> Atomic Accounting Journal
  -> Reconciliation
  -> Decision Ledger + client report + monitoring
```

No stage may silently bypass a failed upstream control. An AI agent can prepare analysis or a recommendation but cannot alter customer permissions, KYC status, suitability, risk limits or execution authorization.

## 2. Canonical decision envelope

Each decision should carry stable references, not duplicate sensitive payloads:
- decision_id, tenant_id, pseudonymous_customer_id;
- identity_status_reference and suitability_profile_version;
- mandate_id and policy_version;
- data_snapshot_ids, provider_id, source_event_time, retrieved_at, currency/unit and license reference;
- analytics_name/version/configuration and calculation timestamp;
- portfolio_snapshot_id, assumptions and constraints;
- risk_gate_version, verdict, reason_codes and evaluated_at;
- approval_required, approval_actor_id/role/time and approval evidence reference;
- paper_order_id, fill_ids, accounting_journal_id;
- reconciliation_status and exceptions.

Reject incomplete envelopes for decisions that require the missing field. Keep raw KYC evidence outside this record.

## 3. Data Gateway controls

- Allowlisted provider adapters only; provider identity must be bound to the adapter configuration, not caller-supplied free text.
- Credentials injected at runtime from a secret manager; never stored in repository or logs.
- Record provider event time separately from retrieval time.
- Enforce instrument, timeframe, date range, currency, unit, entitlement and schema.
- Reject future-dated, stale, out-of-range, empty, malformed and non-finite observations.
- Preserve raw observations and corrections; never silently sort, repair or delete conflicting provider data.
- Add rate limiting, timeouts, retry budgets, circuit breakers and provider health state.
- FX conversion requires a separately validated FX source, timestamp, pair direction and maximum age.
- Provider outage or expired entitlement blocks affected decisions.

## 4. Research and analysis controls

Technical:
- deterministic, tested indicators with explicit parameters and timeframe;
- no look-ahead bias, survivorship bias or unrecorded data adjustment;
- price-action, trend, momentum, volatility, volume and market-structure features;
- signal output is not an order.

Fundamental:
- audited/official filings and licensed datasets;
- period-aware ratios, corporate actions, restatements, currency and accounting basis;
- quality, valuation, profitability, leverage, cash-flow and growth factors;
- stale or incomparable statements are flagged.

Macro/news:
- central-bank and official-statistical data where available;
- event calendar, publication time and revision history;
- source credibility and licensing; NLP sentiment is advisory and versioned.

All research results must state limitations and source coverage. AI narratives must be grounded in structured outputs and must not invent missing values.

## 5. Portfolio and Risk Gate

Portfolio construction must honor customer suitability, mandate, liquidity needs, currency, concentration, correlation, leverage and instrument eligibility. Risk Gate is a separate decision point and fails closed if:
- identity/compliance status is blocked or expired;
- suitability is missing, contradictory or expired;
- data is stale, incomplete, unlicensed or untrusted;
- model/version is not approved;
- portfolio constraints are breached;
- risk service or audit persistence is unavailable.

Risk Gate returns allow/reject plus reason codes. It does not silently resize above policy limits. Human override, if ever permitted, is role-bound, reasoned, time-limited and audited; it cannot override legal or data-integrity holds.

## 6. Paper order/fill/accounting atomicity

Current code has separate SQLitePaperLedger and SQLiteAccountingLedger. They each provide persistence, but they do not yet guarantee one transaction spanning order state, fill record, accounting state and decision/audit event.

Required implementation:
1. Introduce a single PaperAccountRepository / Unit of Work backed by one SQLite database connection and transaction.
2. Validate order/fill identity, side, quantity, price, timestamp, duplicate ID and remaining quantity.
3. Validate fee currency, instrument currency, contract multiplier and FX quote provenance/freshness.
4. Apply order state transition and accounting calculation in memory before writes.
5. In one BEGIN IMMEDIATE transaction, insert fill, update order, append accounting journal, update cash/positions/P&L and append decision/audit references.
6. On any failure, roll back every write.
7. Exact duplicate replay returns the prior committed result; conflicting duplicate IDs fail closed.
8. Add concurrency tests with competing fills and crash/restart tests around transaction boundaries.

Accounting scope must be explicit. Initial paper accounting includes cash, positions, weighted-average cost, fees and realized P&L. Production-grade wealth accounting additionally needs financing/borrow, dividends, coupons, corporate actions, tax lots, settlement, multi-currency cash, FX revaluation and broker/custodian statements.

## 7. Reconciliation and operational recovery

- Reconcile cash, positions, open orders, fills, fees and valuation against the internal ledger.
- Unknown or missing fills, stale FX, unmatched orders or material breaks block new paper decisions until resolved.
- Record break reason, amount, owner, opened_at, resolution evidence and reviewer.
- SQLite online backup helper is not a full disaster-recovery program. Add encrypted off-host backups, retention, monitoring and scheduled restore drills.
- Define RPO/RTO only after measured restore tests.
- Concurrency and idempotency must be tested under parallel requests.

## 8. Required integration test scenarios

- valid observation → accepted quality → reproducible analysis → risk-approved recommendation;
- stale/future/malformed/unlicensed data → no decision;
- blocked KYC or expired suitability → no recommendation/order;
- behavioral contradiction → manual review;
- concentration/currency/liquidity breach → Risk Gate rejection;
- missing human approval → no paper order when approval is required;
- valid order + partial fill → correct cash/position/fees/P&L;
- exact duplicate fill → idempotent no-op;
- conflicting duplicate fill or overfill → reject;
- exception during atomic write → all state unchanged;
- concurrent fills → no overfill or double accounting;
- process restart → identical recovered state;
- reconciliation break → trading/decision hold;
- audit chain mutation → verification failure.

## 9. Definition of done

This vertical slice is complete only when the above flow is executable in tests with a single traceable decision ID, deterministic outputs, atomic state transitions, restart recovery, reconciliation, and no path that bypasses identity/suitability/data/risk gates. Passing isolated unit tests is necessary but insufficient.
