# Security Data Egress Policy v0.5.3

This change codifies the agreed NEXORA data-classification boundary for internal and external AI/vendor processing.

## Policy

- Public data may be used externally only when the relevant license permits the intended purpose.
- Internal data requires a need-to-know basis for internal access. External processing requires customer approval, security approval, and an NDA/DPA.
- Restricted data is blocked from external processing unless customer approval, security approval and an NDA/DPA are all recorded.
- Confidential data may be processed externally only after de-identification and with customer approval, security approval, NDA/DPA, contractual no-retention and verified deletion controls.
- Missing license/usage rights or missing purpose causes denial.

## Scope and limits

The module evaluates policy inputs; it does not itself anonymize data, verify contracts, encrypt payloads, enforce vendor deletion or store an immutable audit log. Those require production data pipeline integrations, vendor due diligence, cryptographic key management and durable audit infrastructure. Never interpret an allowed policy result as proof those technical controls have actually run.

AccessAuditEvent provides a validated event shape for recording actor, tenant, resource, purpose, action, outcome and time.

## Tests

The tests/test_security_data_policy.py suite covers confidential, restricted, internal and public data paths, including missing approvals and license restrictions.
