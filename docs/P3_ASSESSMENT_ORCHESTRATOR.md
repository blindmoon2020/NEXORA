# P3 Synthetic Assessment Orchestrator

## Scope and gate

The orchestrator composes exact approved policy selection, purpose/subject/tenant-bound consent, evidence provenance and freshness, contradiction detection, independent human review and a synthetic hash-linked audit chain. It is deterministic domain code only. All fixtures and identifiers must remain synthetic until P2 is independently accepted.

## Decision flow

1. Select the exact policy ID/version, jurisdiction and purpose. Missing, ambiguous, draft, unapproved or out-of-window policy blocks.
2. Require unrevoked consent bound to the exact tenant, subject, purpose and policy version. Missing or mismatched consent blocks.
3. Require every policy-mandated evidence type. Validate every supplied record for tenant, subject, purpose, verification, jurisdiction, freshness and validity interval. Invalid evidence is non-compensable and blocks.
4. Bind every normalized assertion to the exact evidence snapshot. Contradictions route to human review; no value is selected or averaged.
5. If automated gates pass, create a synthetic human-review case. Automated assessment never becomes an approved suitability decision.
6. Append a payload-digest-only event to the tenant-scoped SHA-256 chain. Invalid prior chains cannot be extended.

## Outcomes

- BLOCKED_POLICY_NOT_APPROVED
- BLOCKED_NO_VALID_CONSENT
- BLOCKED_EVIDENCE_INVALID
- CONFLICT_REQUIRES_REVIEW
- PENDING_HUMAN_REVIEW

A conflict is not a positive outcome. PENDING_HUMAN_REVIEW means only that automated gates passed and a human-review case was opened; it is not an approval.

Every result hard-codes `is_investment_recommendation=false`, `allocation_authorized=false`, and `execution_authorized=false`. The orchestrator has no integration with portfolio construction, orders, execution or the independent Risk Gate, which remains authoritative.

## Limitations

This code does not authenticate reviewers, prove their real authority, persist records, provide API/UI routes, process real investor data, interpret law, validate psychometrics, or set financial thresholds. The audit chain is in-memory and hash-linked, not a digital signature, trusted timestamp, external anchor, or protection against full-chain rewrite. P2 remains OPEN / NOT ACCEPTED FOR PRODUCTION; production use and client-facing outcomes remain blocked.
