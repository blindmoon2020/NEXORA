# Risk-Gated Paper Execution Workflow v0.5.7

This change connects the existing independent Risk Gate to the persistent SQLite paper order ledger through an explicit human-approval boundary.

## Flow

1. Validate execution mode; LIVE is rejected.
2. Evaluate the proposed order through the independent Risk Gate.
3. If Risk Gate rejects, return REJECTED_BY_RISK and create no paper order.
4. If Risk Gate approves but human approval is absent, return PENDING_HUMAN_APPROVAL and create no order.
5. Only after both checks pass is a PENDING paper order persisted to SQLite.
6. Existing paper-ledger fill idempotency, terminal-state checks and reconciliation remain separate controls.

## Limitations

- This workflow is paper-only and has no broker or exchange connectivity.
- Human approval is supplied as a boolean by the caller; a production system must derive it from authenticated, role-authorized, MFA-protected approval records with actor/time/audit evidence.
- Risk state must be loaded from a durable, authoritative store and updated atomically with order lifecycle events; this wrapper accepts a caller-provided snapshot.
- Paper order persistence and a separate decision/audit ledger are not one atomic transaction in this workflow. Production orchestration needs a transactional outbox or a single transaction boundary.
- The current sizing assumes the Risk Gate's units map to the instrument's executable quantity. Contract multipliers, lot sizes, currency conversion, tick size and venue rules need instrument metadata before any broker integration.

## Tests

The tests/test_paper_execution_workflow.py suite covers Risk Gate rejection, missing human approval, successful paper persistence and explicit live-mode rejection.
