# Research, Governance and Intelligence Review — 2026-12-14

**Scope:** 8 research source modules, 3 governance/intelligence/foundation modules and 8 focused tests inspected on main.
**Review type:** focused static file-by-file review. No external market-data provider, independent Quant adjudication or production research deployment was validated.
**Decision:** useful point-in-time and overfitting controls exist; evidence origin, replication attestation and production governance remain open.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| src/nexora/research/analytics_layers.py | PASS — descriptive technical features | Implements bounded indicators and explicit lookback windows; calculations use floats and depend on correctly sourced, adjusted observations. |
| src/nexora/research/experiment.py | PASS with reproducibility gap | Manifest binds experiment identity, dataset snapshot digest, code commit, configuration digest, cost assumptions and preregistration. The configuration is represented by a digest, not a retrievable immutable configuration artifact in this manifest. |
| src/nexora/research/market_alignment.py | PASS — temporal alignment | Rejects misaligned timestamps, missing/duplicate observations and incompatible source grids. It cannot certify vendor source truth or licence rights. |
| src/nexora/research/overfitting.py | PASS — statistical guardrails | Provides probability-of-backtest-overfitting and deflated-Sharpe style diagnostics with finite/sample checks. These are diagnostics, not proof of future profitability. |
| src/nexora/research/point_in_time.py | PASS with input defect | Dataset snapshots preserve source-specific revision streams and exclude future-known revisions; universe membership and feature/label timing guard against survivorship/look-ahead. Snapshot hashes are explicitly not vendor signatures. A generator containing malformed membership objects can be exhausted before the second validation pass; PR #254 adds one-pass sequence validation and is pending CI. |
| src/nexora/research/portfolio_validation.py | PASS — bounded liquidity/concentration stress | Computes concentration, effective positions, correlation-to-one stress and ADV participation liquidation days. It does not model market impact, order-book depth, nonlinear instruments or stressed ADV unless inputs are supplied. |
| src/nexora/research/postgres_store.py | PASS with independent-review gap | Tenant-scoped snapshot persistence, run registration and evaluation metadata. Replication requires a different reviewer subject from the author, but independently_reproduced is a caller boolean and result_sha256 is only a digest; the artifact and independent run are not verified here. |
| src/nexora/research/validation.py | PASS — explicit cost model | Computes gross/net return, volatility, drawdown and profit factor with spread, slippage, commissions, financing, borrow, market impact and FX costs. Cost assumptions remain caller inputs and must be empirically calibrated. |
| src/nexora/governance/decision_ledger.py | LEGACY / NOT FOR PRODUCTION | SQLite append-only local decision ledger with hash chain and idempotency. No tenant RLS or external immutable anchor; a privileged local writer can rewrite the chain unless independently anchored. |
| src/nexora/intelligence/evidence.py | PASS as advisory aggregation; provenance gap | Freshness weighting and dependency clustering reduce duplicate-source weight. Confidence, reliability, source IDs and dependency keys are supplied by callers; no source signature/registry verifier exists. Never treat consensus as verified market truth or an execution decision. |
| src/nexora/platform_foundation.py | LEGACY / NOT FOR PRODUCTION | Early educational/prototype foundation for onboarding, suitability, data entitlements, local rate limiting and research summaries. It lacks production KYC/AML/sanctions, validated psychometrics, tenant PostgreSQL enforcement and signed policy governance. Do not wire into production API. |
| tests/test_analytics_layers.py | PASS — indicator known-answer tests | Covers deterministic calculations and input boundaries; not independently sourced market-data validation. |
| tests/test_phase10_point_in_time.py | PASS — PIT and liquidity controls | Covers future revisions, survivorship, feature/label leakage, corporate-action revisions, correlation stress and ADV liquidation. PR #254 adds malformed-sequence cases. |
| tests/test_phase6_market_alignment.py | PASS — temporal alignment cases | Covers cross-market timestamps, gaps, duplicate observations and source alignment boundaries. |
| tests/test_research_analytics_layers.py | PASS — analytics regressions | Covers technical feature values and invalid inputs. |
| tests/test_research_experiment_manifest.py | PASS — reproducibility manifest | Covers preregistration, immutable manifest hashes, split embargo and digest changes; does not prove external config artifact availability. |
| tests/test_research_overfitting.py | PASS — statistical diagnostics | Covers PBO/deflated-Sharpe boundaries and insufficient sample rejection. |
| tests/test_research_postgres_store.py | PASS — tenant and reviewer gates | Covers authenticated tenant writes, idempotency, split validation, author/reviewer separation and replication attestation. Test doubles do not prove an independent external rerun. |
| tests/test_research_validation.py | PASS — cost and return metrics | Covers transaction-cost components, compounding, drawdown, invalid values and numeric overflow. |

## Findings

1. **RESEARCH-REPLICATION-001 — High, independent validation:** PostgresResearchStore records independently_reproduced=True based on the authenticated reviewer’s boolean attestation and a result hash; it does not verify a second run artifact, environment, code/data/config digests or independent output. Require a second immutable run manifest and artifact verification before counting a replication as independent.
2. **RESEARCH-CONFIG-002 — Medium, reproducibility:** ResearchRunManifest binds configuration_sha256 but does not itself persist or resolve the immutable configuration artifact. Store the canonical config artifact or a content-addressed reference and verify it on replay.
3. **RESEARCH-SOURCE-003 — High, source governance:** Point-in-time snapshots and research features carry source IDs but do not authenticate provider identity, licences or vendor corrections. A deterministic snapshot hash proves content identity only, not source truth.
4. **INTELLIGENCE-EVIDENCE-004 — High, provenance:** Evidence confidence/reliability/dependency metadata is caller-supplied. Correlation clustering is useful but cannot prove evidence independence. Keep intelligence output advisory and require independently validated inputs.
5. **GOVERNANCE-LEDGER-005 — High, audit durability:** SQLite decision ledger is suitable for local learning/testing only; production decisions require tenant-scoped PostgreSQL audit and an off-database immutable anchor.
6. **FOUNDATION-PROTOTYPE-006 — Critical, deployment exclusion:** platform_foundation.py is a prototype and must not be used as the production onboarding, suitability, KYC or authorization system. Use the independent Security/Identity/Suitability modules instead.
7. **RESEARCH-STAT-007 — Medium, claims:** statistical backtest corrections and execution-cost models are only as good as the sample, universe, corporate-action and cost inputs. No strategy return, alpha or profitability claim is justified by these unit tests.

## Acceptance

- Point-in-time snapshot hashes and anti-lookahead checks are positive engineering controls, not signatures or proof of source truth.
- Independent replication requires a separately authenticated reviewer but still needs verified second-run artifacts.
- The prototype foundation and SQLite decision ledger remain excluded from production.
- No live data, model accuracy, investment suitability or profitability claim is approved by this review.
- This review covers the listed 19 files only; it does not complete the 344-file Stage 6 inventory.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
