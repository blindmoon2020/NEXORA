# NEXORA — Four-Repository File-Level Capability Audit & Transfer Closure v0.6.0

**Review date:** 2026-12-06  
**Target:** NEXORA standalone repository, `main` after merge of PR #21  
**Base main commit:** `ab2d8b97b6942a43b0f33ceaeb5a4d06c3689464`  
**Purpose:** close the capability-focused source review and selective transfer before beginning Stage 1 Production Readiness.

## 1. Executive decision

The four repositories have been reviewed at repository, branch and NEXORA-relevant capability-file level. Useful methods have been reimplemented under NEXORA contracts; unsafe, unvalidated, redundant or tightly coupled code has been rejected or explicitly deferred. No source repository was modified.

**Closure meaning:** the source repositories are closed as wholesale migration candidates. NEXORA is the only product source of truth. A future source-reuse request must identify a specific capability and reopen review through a dedicated NEXORA PR with source SHA, rights/dependency review, tests and acceptance evidence. This closure is not a claim that every unrelated image, static-site asset, generated file, education attachment or historical artifact in the four repositories was line-by-line audited.

The selected capability-bearing files and every discovered branch containing relevant portfolio, governance, hardening or education work are accounted for below. The source transfer is a clean NEXORA-native reimplementation; no source files were copied wholesale.

## 2. Repository and branch inventory

| Repository | Branches found | Branch review and decision |
|---|---|---|
| `AURORA_PROJECT` | `aurora-v2`, `master`, `gh-pages` | `aurora-v2` is the active engineering reference. `master` is 107 commits behind. `gh-pages` has no common ancestor with `aurora-v2` and is treated as a static-site artifact, not a code source. |
| `aurora-quant-platform` | `main` | Single active branch; no branch-specific code fork identified. |
| `AURORA-CAPITAL-` | `main`, `aurora-v2`, `gh-pages`, `gh-pages-clean` | `main` is the current code reference. `aurora-v2` and `gh-pages` are 12 commits behind; `gh-pages-clean` is 27 commits behind. No unique capability requiring transfer was identified on those older branches. |
| `AURORA-CEO` | `aurora-v2`, `education-foundation`, `master`, `feature/portfolio-comparison-demo-2026-12-05`, `feature/portfolio-construction-cvxpy-2026-12-05`, `feature/portfolio-profiles-implementation-2026-12-05`, `hardening/audit-fixes-2026-12-03`, `hardening/education-harmonization-2026-12-03`, `product/icp-ch-str-01` | Feature branches are divergent from the education branch and were reviewed individually. Selected portfolio modules were adapted. The education branch remains separate. The old `master` branch is 17 commits behind `education-foundation`. |

### AURORA-CEO branch-specific findings

- `feature/portfolio-construction-cvxpy-2026-12-05`: contains the optional CVXPY minimum-variance prototype, five-profile catalogue and tests. The portfolio modules were adapted into NEXORA with stricter solver-output checks.
- `feature/portfolio-profiles-implementation-2026-12-05`: contains the five-profile suitability contract and tests. Adapted into NEXORA; thresholds remain DESIGN-ONLY pending qualified calibration.
- `feature/portfolio-comparison-demo-2026-12-05`: contains a static demo, sample payload and a related profile implementation. The payload contract is represented by NEXORA's profile comparison output; demo/sample UI code was not copied.
- `hardening/audit-fixes-2026-12-03`: contains fixes for journal truncation, non-finite risk inputs and Candle validation, with a reported successful 3-version CI matrix and 85 tests on Python 3.11. NEXORA already has independent SQLite/hash-chain audit, numeric validation and data contracts; no cherry-pick was needed.
- `hardening/education-harmonization-2026-12-03`: contains the completed CH-STR-01 Persian DOCX/PDF handout and intermediate CH-STR-02 work. These remain in AURORA-CEO; unfinished education is not mirrored.
- `product/icp-ch-str-01`: contains ICP v0.1 with status DESIGNED / NOT VALIDATED. It is a product discovery input, not validated customer evidence.
- `aurora-v2`: contains an early NEXORA blueprint folder. Its architecture/decision concepts are superseded by the standalone NEXORA repository; no duplicate project folder is imported.

## 3. Completed capability transfers

All target modules are NEXORA-native implementations. Source commit SHAs below identify the exact reviewed source file; target blob SHAs identify the files created in this branch.

| Source repository / branch | Reviewed source file (source SHA) | NEXORA target (target SHA) | Decision and hardening |
|---|---|---|---|
| `aurora-quant-platform/main` | `aurora/core/asset_universe.py` — `654039dd7edc822becfe32a9d7ae6825f1bb9db7` | `src/nexora/data/instruments.py` — `0431d67f4e44d6ad0c14facb86700de037854642` | Adapted the instrument/venue master contract and explicit verification boundary. No static catalogue rows imported; unverified contract, venue or settlement facts cannot become investment-ready. |
| `aurora-quant-platform/main` | `aurora/data/news_calendar.py` — `1a8800006a0378b3ab8bbe78f7fb1498b4496060` | `src/nexora/data/news.py` — `4f8b1265285276c5dcd9763918c4ac73fef24994` | Adapted pure RSS/Atom parsing and event-risk concepts. Removed network fetching from the parser; rejects DTD/entity declarations and oversized feeds. Calendar coverage must be COMPLETE, current and source-backed or the gate rejects new risk. |
| `aurora-quant-platform/main` | `aurora/portfolio/risk_budget.py` — `3ed48d1c019ef2b480b0b7e6c99edce7c206294f` | `src/nexora/portfolio/risk_allocation.py` — `a2f467ce944b13aea7cd9bde2eb74332ee91d06b` | Adapted equal-risk-contribution coordinate updates. Wrapped them in NEXORA finite/symmetric/PSD covariance validation, convergence checks and contribution-balance verification. |
| `AURORA-CEO/feature/portfolio-profiles-implementation-2026-12-05` | `aurora_v2/aurora/portfolio_profiles.py` — `7750295e0f0a002e21fde5bec3a662d831a30138` | `src/nexora/portfolio/profiles.py` — `b8a22e4493dd51de072af38609e42f428547b5f9` | Adapted five stable profile rows, separate risk capacity/tolerance, jurisdiction/data gates and visible NOT_ELIGIBLE/UNASSESSED states. Thresholds are marked DESIGNED, not validated suitability policy. |
| `AURORA-CEO/feature/portfolio-construction-cvxpy-2026-12-05` | `aurora_v2/aurora/portfolio_construction.py` — `4b0335b57fffbec2c632ddfecd3154b38bfe95f7` | `src/nexora/portfolio/optimizer.py` — `f0c83dea34b9227e958e6d6a1669e75b0da9d8a1` | Adapted optional CVXPY constrained minimum-variance construction. NEXORA adds strict input validation and post-solver checks for non-negative/full-investment weights, per-instrument and group caps, volatility, turnover and transaction costs. No silent constraint repair. |
| `AURORA_PROJECT/aurora-v2` | `aurora_v2/aurora/validation/pbo.py` — `318f4928125ddf27df2cb03ee0e7c72bdb172821` | `src/nexora/research/overfitting.py` — `9d561d65a07ce37951b1565a56f4fe670bca9d44` | Reimplemented CSCV/PBO with strict finite/shape/split/computation bounds, deterministic exact combination count and mid-rank tie treatment. Rejects excessive combinatorial work rather than silently subsampling. |
| `AURORA_PROJECT/aurora-v2` | `aurora_v2/aurora/stats.py` — `bcd2e1bc8eb7f2f6b0a1348836c8ef99ff2712a4` | `src/nexora/research/overfitting.py` — `9d561d65a07ce37951b1565a56f4fe670bca9d44` | Reimplemented the Deflated Sharpe diagnostic using per-period Sharpe, trial dispersion and higher moments, with strict validation and explicit trial count. |
| `AURORA_PROJECT/aurora-v2` | `aurora_v2/aurora/data/validate.py` — `d1821af43f1a3835e264c4fab13176d4f49625a0` | Existing `src/nexora/data/quality.py` — `20edbf4a249411d37e07114e7389833a0a48bb18` | Method comparison completed; NEXORA's non-mutating inspector preserves original order and never sorts, deduplicates, drops or repairs source observations. The source validator's silent normalization behavior is rejected. |
| `AURORA_PROJECT/aurora-v2` | `aurora_v2/aurora/validation/walkforward.py` — `7525b877cda59538a339c70a64b4714419b17a87` | Existing `src/nexora/research/validation.py` — `f4fe7f63e036025d75c0aee42c5abde0c7192122` | Walk-forward and embargo methodology is represented in NEXORA's own research contracts and split implementation; source-specific Candle/StrategyDNA/backtest coupling was not copied. |

### Existing NEXORA implementations that supersede source code

| Source capability reviewed | Source path / SHA | NEXORA equivalent and evidence | Decision |
|---|---|---|---|
| Risk engine / order risk | `AURORA_PROJECT/aurora_v2/aurora/risk/engine.py` — `72c72ef6df5af7690fe1d5480bbcc637836e91a5` | `src/nexora/risk/gate.py` — `721259863008831f5d2e365a4eccda051e046f60`; persistent state `src/nexora/risk/sqlite_state.py` — `0dd97d8ea130fcba379635b410df5020205e41e1` | Do not transplant an in-memory order-level engine as a portfolio Risk Gate. NEXORA has an independent veto boundary and persistent state. Further Stage 1 and model-risk audit remains separate. |
| Paper broker | `AURORA_PROJECT/aurora_v2/aurora/execution/paper.py` — `12805cd35175a36c43ed9b7bad6a3c331cfa6d03` | `src/nexora/execution/sqlite_ledger.py` — `940394e9559ad641db653f56de499c645defa448`; accounting `src/nexora/execution/sqlite_accounting.py` — `7ea3b0803205e247f1ec83efe901f1b3f8c38cb0` | NEXORA's persistent/idempotent paper ledger and accounting are the stronger base. Broker adapter remains disabled. |
| Decision journal | `AURORA_PROJECT/aurora_v2/aurora/journal/decision_log.py` — `642389ed80a4d74569a75af857d2d14c5a2f1d00` | `src/nexora/governance/decision_ledger.py` — `1ff06f7730be7f5af4af132c5323a31e061948d4` | Source implementation truncates an existing log on initialization; do not copy. NEXORA uses persistent hash-chain verification. |
| Evidence governance and consensus | AURORA-CEO governance/evidence design and source records; selected source implementation path not verified on the reviewed education branch | `src/nexora/intelligence/evidence.py` — `77d415a83027f6e8bf67acac40f5aa5172ac183d`; PR #10 | NEXORA's evidence provenance, freshness and dependency-aware consensus were implemented earlier. Do not claim correlated agreement is truth; calibration and lineage inference remain open. |
| Human-led decision governance | `AURORA-CEO/feature/portfolio-construction-cvxpy-2026-12-05/aurora_v2/docs/governance/HUMAN_LED_INVESTMENT_DECISION_POLICY.md` — `6dce2ca8094ff08a6bb9ef95dddb02da41257062` | `src/nexora/platform_foundation.py` — `8d1588bd5c4fa01fb8d97589df61965767694bf1`; paper execution workflow PR #18 | Policy principles are represented in NEXORA controls; production identity-backed approval and end-to-end operational proof remain future work. |

## 4. Explicit rejection decisions

| Repository / file | Reviewed SHA | Finding | Decision |
|---|---|---|---|
| `AURORA-CAPITAL-/psychological_assessment.py` | `dfb8969369545f0646937c8db788ce8777693f62` | The assessment module contains a split/corrupted string token in its module map; the file is not a trustworthy executable assessment engine. Its scores and claims of research standards are not validated. | Reject code and scores. Retain only questionnaire topic taxonomy as discovery input; design a new instrument with qualified financial/behavioral experts. |
| `AURORA-CAPITAL-/security_system.py` | `099f1e91da4c839e849fff76bda76a6332e045ee` | Process-memory customer/session stores; `_verify_password` compares the supplied plaintext password directly with the stored hash; SHA-512 with a salt is not a password KDF; claimed AES encryption is a SHA-512 digest with a hard-coded key and has no reversible decryption. | Reject completely as an authentication/encryption implementation. Use a reviewed identity provider, standard password hashing and managed cryptography in Stage 1. |
| `AURORA-CAPITAL-/backend/price_service.py` | `cfbbd02c12d8c8ed91418e2000c5b2a440df0930` | Random simulated fallback prices/order books are returned as data; historical crypto request uses the Bitcoin market-chart endpoint for any supported crypto symbol. | Reject as a source of investment data. No synthetic fallback may be displayed as live or used in research. |
| `aurora-quant-platform/aurora/data/news_calendar.py` | `1a8800006a0378b3ab8bbe78f7fb1498b4496060` | Original event gate can treat an empty event list as safe; feed fetching is coupled to network I/O without NEXORA's required URL/egress controls. | Only pure parser concepts adapted. Empty/partial/expired calendar now fails closed; no fetcher is imported. |
| `aurora-quant-platform/aurora/data/data_cache.py` | `52511aac7496241f0b59990b043b16c9c635b6e4` | Local raw-response cache lacks the complete encrypted, tenant-aware retention and lifecycle guarantees required by NEXORA. | Do not copy. Continue NEXORA source-aware persistence; tenant-aware encrypted cache remains a Data Gateway product task. |
| `aurora-quant-platform/aurora/advice/onboarding.py` | `04daa2c453c901f686b91a9f15f6be965b6ebc02` | Fixed template weights and broad risk labels are not a validated suitability instrument. | Do not copy scoring. Use the NEXORA mandate/profile boundary; calibrate with qualified experts. |
| `AURORA_PROJECT/aurora_v2/aurora/backtest/runner.py` | `2aee3b323928c522242baaabc0d02d2d6a451d51` | Useful next-bar/gap/spread/slippage/commission methodology, but the runner is coupled to source-specific strategy, broker, event and Candle types. | No blind file copy. Methodological controls are retained in NEXORA research and explicit cost assumptions. A complete multi-asset portfolio simulation engine remains a separately scoped product capability, not a source-repository merge. |
| `AURORA_PROJECT/aurora_v2/aurora/execution/costs.py` | `89ed7737407641f67272a0b1add5536a9bfd8607` | Source-specific swap table and calibration semantics do not provide a complete multi-asset financing/fees/tax/FX cost service. | Do not copy as production TCA. NEXORA keeps explicit cost assumptions; instrument-specific calibrated cost feeds remain a Data/Execution backlog item. |
| `AURORA_PROJECT/aurora_v2/aurora/portfolio/risk_budget.py` | `3ed48d1c019ef2b480b0b7e6c99edce7c206294f` | Contains useful risk budgeting, but also heuristic shrinkage, incomplete input checks and covariance paths that are not protected by NEXORA's PSD validation. | Use only the validated ERC method from the quant-platform implementation; do not transfer the shrinkage heuristic or raw stress covariance routine. |
| `AURORA-CEO/feature/portfolio-comparison-demo-2026-12-05` demo assets | Branch diff reviewed | Static demo and sample payload are not production customer workflows or validated market data. | Do not copy demo server/sample payload into the product. NEXORA exposes a backend comparison contract only. |

## 5. Tests and validation added in NEXORA

| Test file | Coverage |
|---|---|
| `tests/test_instruments.py` — `e81f24c612f5dfb5993acc915f1c766e426280f0` | Explicit instrument/venue resolution, duplicate rejection, verification and inactive-instrument gates, invalid metadata |
| `tests/test_news.py` — `b3cd76566a0ffd8a30a9cf166b79329e9fa7b387` | RSS/Atom parsing, XML size/DTD protections, source-backed calendar, incomplete/stale calendar rejection, high-impact pre/post windows |
| `tests/test_risk_allocation.py` — `adbcd3eaa9104c4293a7d28c512c62cb5805a6ad` | ERC balance, zero-variance sleeves, covariance validation and convergence controls |
| `tests/test_portfolio_profiles.py` — `16524a8ca2cdb73324fa30f7ccdf0b43470c932a` | Five visible profiles, capacity vs tolerance, hard jurisdiction/data gates, unassessed states and non-executable output |
| `tests/test_portfolio_optimizer.py` — `f72670987127d803b28160c545f8e0cdbf7000c8` | Missing approvals, instrument eligibility, covariance and cap failures, optional solver candidate, human-only output and constraints |
| `tests/test_research_overfitting.py` — `59a2d6b5a38bbbf39dae0bda9fb83cfbc5ab8fd5` | CSCV/PBO determinism, tied ranks, bounds, finite inputs, DSR output and trial validation |

The branch adds an optional `portfolio` dependency extra (`cvxpy>=1.6,<2.0`) while keeping the base installation dependency-free. CI includes a separate Python 3.11 job for the optional optimizer. The exact workflow result is recorded in the PR and must be green before merge.

## 6. Source rights and dependency boundary

- `aurora-quant-platform` declares MIT licensing. The methods were reimplemented under NEXORA interfaces; if any original source text is copied in a future change, retain the applicable MIT notice and review transitive dependencies.
- Targeted checks found no root or `aurora_v2/LICENSE` file in the reviewed AURORA_PROJECT, AURORA-CAPITAL- or AURORA-CEO source locations. No source code was copied verbatim from those repositories in this transfer.
- Owner-provided authorization to reuse internal project knowledge does not replace third-party dependency, data-license, market-data redistribution or external vendor contract review.
- The optional CVXPY dependency is not installed in the base runtime. Before production, pin and inventory the full solver dependency set, generate an SBOM, scan licenses/vulnerabilities and record solver/version information with every optimization run.

## 7. Items explicitly not claimed as completed

The source-repository review is closed; the following product capabilities remain open and must not be misrepresented as transferred or production-ready:

1. Licensed live market-data adapters and vendor entitlements.
2. Full instrument catalogue with verified exchange sessions, lot/tick, multiplier, settlement and corporate-action metadata.
3. SSRF-safe network ingestion for approved RSS/Atom sources and a maintained economic-event calendar.
4. Distributed throttling, durable queues, encrypted tenant-aware cache and provider SLA monitoring.
5. Calibrated suitability thresholds and validated behavioral instruments.
6. Full multi-asset backtest/simulation engine and calibrated transaction-cost, financing, tax and FX models.
7. Independent validation of covariance, portfolio optimizer, PBO/DSR and all risk models on licensed point-in-time data.
8. Production AI providers, model registry, privacy contracts and model/data lineage.
9. Production identity/KYC/KYB, KMS, SIEM, pen testing and incident response.
10. Approved education synchronization from AURORA-CEO; CH-STR-02 remains in progress in the reviewed education branch.

These are NEXORA roadmap items. They do not justify merging historical branches or copying unsafe source code.

## 8. Closure rules and next gate

- All four original repositories remain unchanged.
- NEXORA is the sole product source of truth.
- Do not merge old source branches into NEXORA wholesale.
- Any future transfer requires a named capability, source path/SHA, rights review, NEXORA-native implementation, negative/recovery tests, CI and a reviewed PR.
- Do not start Stage 1 Production Readiness until this audit PR is merged and its CI is green.
- After source closure, Stage 1 begins with a separate file-by-file audit of the current NEXORA security, identity, authorization, data-egress, secrets, audit and deployment code. The source transfer branch must not be treated as the Stage 1 security audit.

**CI evidence:** GitHub Actions run #47643471287 on commit `13415333862b5ea11093f0ba0d81fad2850bfd4c` completed successfully. The base suite reports **165 passed, 2 skipped** on Python 3.12; the optional CVXPY optimizer job reports **6 passed** on Python 3.11 (CVXPY 1.9.4 / Clarabel 0.11.1 in that run). The skipped base tests are the optional optimizer tests, which are executed in the dedicated optional-dependency job.

**Closure status:** PR #21 was merged into `main` as commit `0054cc72bcd310a4cf8f31bac1f88cff100bd146`. Post-merge GitHub Actions run #47643836393 completed successfully: base suite 165 passed / 2 skipped; optional CVXPY suite 6 passed. The source repositories are not modified. The source-repository closure gate is therefore satisfied; Stage 1 may now begin as a separate audit.
