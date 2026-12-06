# NEXORA Hardening Batch v0.1.3 — Source Reuse and Acceptance

## Source repositories reviewed
- AURORA_PROJECT (aurora-v2): provider contracts, strict order/fill lifecycle, fee schedules, cost sensitivity, decision journaling and execution reconciliation patterns. Transferred as design guidance; source implementation is not copied blindly.
- aurora-quant-platform: local SQLite market-data cache, provider adapters and research cost modelling. Its cache pattern informed local persistence; source cache's INSERT OR IGNORE semantics were not adopted for conflicting market observations.
- AURORA-CAPITAL-: onboarding and behavioral/suitability assessment concepts. Its psychological score-to-risk assumptions and legacy backend patterns are not promoted into investment suitability without validation, consent, privacy review and independent calibration.
- AURORA-CEO: governance, human oversight and education traceability remain source-of-truth. Incomplete lesson handouts are not copied as completed education.

## This batch
- Adds an atomic SQLite accounting ledger: fill identity, accounting state and audit event commit together.
- Adds a tamper-evident append-only decision hash chain.
- Adds SQLite online backup and integrity verification helpers.
- Retains PSD covariance rejection and strict provider/data quality boundary from the prior work.
- Adds deterministic tests for atomic persistence, duplicate replay, hash-chain verification and backup restore.

## Remaining production gates
- Hash chain is tamper-evident, not cryptographically signed or protected from an administrator rewriting the entire database.
- SQLite is single-host persistence; no multi-node consensus, encryption-at-rest policy or managed key rotation.
- Backup helper is a local primitive; scheduled off-host encrypted backups, retention, restore drills and RPO/RTO validation remain operational work.
- Decision records still require a formal schema, actor identity, approval evidence, policy version, data/model lineage and retention policy.
- Suitability concepts require validated psychometrics and regulatory review; no client profile is inferred from legacy questionnaire scores.
- Full accounting still excludes financing, borrow, dividends, corporate actions, tax lots, settlement and stale-FX validation.
- No live execution path is enabled.
