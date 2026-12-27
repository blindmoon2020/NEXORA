# NEXORA Monitoring, Alerting and Incident Response Runbook

**Status:** Operational preparation only — not evidence of deployed monitoring or an active on-call service.  
**Applies to:** Synthetic-data Staging and future controlled environments.  
**Related:** ADR-0040; Issues #155, #320 and #337.

## 1. Operating boundary

This runbook defines the minimum operator workflow. It does not configure an exporter, dashboard, alert receiver, paging service or on-call rota. No alert threshold, retention period, severity SLA or RPO/RTO objective is assumed here; accountable Operations, Security, Risk and Privacy owners must approve those values before deployment.

Until persistent Staging and an independently tested alert path exist:
- GitHub Actions results are CI evidence, not continuous monitoring.
- CI artifacts are not a durable monitoring backend.
- A local dashboard or log file is not proof of alert delivery.
- No service may ingest real investor data under this runbook.
- Paper execution only; broker dispatch and live trading remain disabled.

## 2. Required telemetry catalogue

Use vendor-neutral metric names and structured events. Exporters and backends are deployment configuration, not application dependencies.

| Area | Required signal | Required dimensions / safeguards |
|---|---|---|
| Service | startup, readiness, dependency availability | service and deployment version; never raw credentials |
| API | request count, latency distribution, response/error class | route template, method, status class; no raw URL query or payload |
| Worker | events claimed/ACKed, processing latency, failures | handler/topic and outcome; no tenant ID or event payload |
| PostgreSQL | pool in-use/idle/wait, checkout timeout, transaction failure, connection saturation | database role and bounded operation label; no DSN |
| Outbox/Inbox | pending age, backlog, lease expiry/takeover, retry, replay, duplicate suppression, quarantine/DLQ | bounded state/reason labels; no event body |
| Backup/restore | last successful backup age, upload/verification failure, restore drill age, integrity failure | provider capability/result; no object credentials or plaintext key |
| KMS | operation latency/failure, denied unwrap, rotation/revocation state | operation and result only; never key bytes or wrapped/plaintext material |
| Identity/security | authentication failure, authorization denial, cross-tenant denial, MFA/step-up failure | reason code and service; no JWT, cookie, session token or personal data |
| Data Gateway | rejected stale/invalid/unlicensed input, entitlement denial, provenance failure | source class and reason; no licensed payload |

Metrics must use bounded-cardinality labels. Do not label by tenant, investor, account, instrument ID, user ID, token, request ID or arbitrary exception text. Correlation IDs belong in access-controlled logs/traces only when privacy review permits.

## 3. Logging and trace hygiene

- Emit structured records with UTC timestamps, service/version, severity, event name and bounded reason code.
- Scrub authorization headers, cookies, passwords, API tokens, DSNs, private keys, plaintext DEKs, wrapped key material and investor payloads before emission.
- Do not log request/response bodies for identity, suitability, portfolio, execution, backup or KMS routes.
- Restrict log-reader access separately from service runtime access.
- Define retention only after written Privacy/Legal approval; do not silently add a cleanup job.
- Record clock synchronization status for audit correlation; do not treat application timestamps as trusted timestamps.

## 4. Alert catalogue — thresholds require owner approval

Configure alerts only after the named owners approve threshold, evaluation window, destination, escalation and runbook link.

| Alert family | Trigger condition to parameterize | First response |
|---|---|---|
| Service unavailable | readiness or critical dependency remains unhealthy | confirm scope; stop new work if safety state is uncertain |
| PostgreSQL saturation | pool wait/timeouts or connection failures exceed approved bound | reduce/stop worker intake; preserve DB diagnostics; do not raise pool limits blindly |
| Worker stalled | backlog age grows while ACK/throughput falls | inspect lease and dependency health; avoid manual replay before idempotency review |
| Duplicate/lease anomaly | duplicate financial effect, stale lease mutation or fencing violation | halt affected paper workflow; preserve evidence; escalate to Risk/Security |
| Backup integrity | digest, size, version, retention or restore verification fails | mark backup unusable; do not delete prior known-good copies; halt destructive rotation |
| KMS unavailable/denied | unwrap failure, unexpected key status or tenant/purpose mismatch | fail closed; do not substitute local/static keys |
| Tenant isolation | any cross-tenant access succeeds or tenant context is ambiguous | immediate incident; disable affected service path and preserve evidence |
| Authentication/privilege | suspicious admin grant, MFA bypass or signing-key anomaly | revoke/contain using approved authority model; do not improvise global revocation |
| Data entitlement/provenance | source rights, freshness or provenance cannot be verified | reject input; do not silently substitute another source |

## 5. Incident handling sequence

1. **Detect and record:** capture alert ID, UTC time, service/version, affected environment and operator identity. Avoid copying secrets or investor data.
2. **Protect:** if authorization, tenant isolation, ledger integrity, KMS custody or execution safety is uncertain, stop the affected intake/worker/paper workflow using the approved control path. Do not resume automatically.
3. **Preserve:** retain relevant sanitized logs, workflow run links, artifact identifiers and SHA-256 digests. Preserve database and backup state before repair.
4. **Triage:** classify the affected boundary (identity, tenant/RLS, database, worker, backup, KMS, data entitlement, risk or execution). Record observed facts separately from hypotheses.
5. **Escalate:** notify the accountable Security, Risk, Database/Operations and Privacy/Legal owners according to the approved contact matrix. The matrix must be populated before Staging acceptance.
6. **Recover:** use a reviewed rollback or restore procedure. Verify database identity, schema, tenant isolation, audit continuity, data integrity and worker idempotency before reopening.
7. **Approve restart:** require the independently authorized clearance evidence applicable to the affected control. A green health check alone is not sufficient.
8. **Close:** record timeline, impact, evidence hashes, root cause, corrective action, reviewer and residual risk. Do not remove the incident record through routine cleanup.

## 6. Required operator records

For each drill or incident, retain:
- environment and exact deployed commit/image digest;
- alert rule version and approved threshold source;
- detection, acknowledgement, containment, recovery and validation timestamps;
- affected components and data classification (never include actual sensitive payload);
- workflow/log/artifact references and SHA-256 digests;
- backup object/version and key identifier references (never key material);
- restore target identity and independent validation result;
- operator, approver, reviewer identities and conflict disclosures;
- decision to resume, evidence digest and unresolved risks.

## 7. Pre-deployment checklist

- [ ] Operations owner and backup owner named.
- [ ] Security, Risk, Database, Privacy and Legal escalation contacts approved.
- [ ] Alert thresholds and evaluation windows approved by accountable owners.
- [ ] Alert delivery tested end-to-end to the actual on-call destination.
- [ ] Dashboard access is least-privilege and audited.
- [ ] Metrics/logs/traces pass secret and personal-data redaction tests.
- [ ] Backup age/integrity and KMS denial alerts are exercised.
- [ ] Tenant-isolation failure drill proves containment.
- [ ] Incident and restore exercise witnessed independently.
- [ ] Recovery and restart authority documented; no self-approval by implementer.
- [ ] Log/metric retention schedule approved; no invented default.
- [ ] Evidence bundle preserved with hashes.

## 8. Acceptance status

This document is a preparation artifact only. It does not establish:
- persistent monitoring, alert routing, pager delivery or an on-call service;
- approved thresholds, retention or service-level objectives;
- independent incident/restore witness;
- production KMS/HSM, remote backup or persistent Staging;
- P2 acceptance or permission to process real investor data.

Track deployed evidence and independent approvals in Issue #155. Track remote backup, separate-target restore and KMS evidence in Issue #320.
