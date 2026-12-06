# Four-repository comparative audit — NEXORA decision

**Review date:** 2026-12-05  
**Scope:** static review of owner-provided GitHub repositories and their visible default/work branches. No full independent runtime, penetration, legal or broker integration audit is claimed.

## Repository inventory

| Repository | Branch | Visibility | Approx. size | Files | Assessment |
|---|---|---:|---:|---:|---|
| aurora-quant-platform | main | public | 1.1 MB | 301 | Broad modules for data, analytics, portfolio, risk, SaaS and deployment; reality-check document acknowledges API/broker gaps. |
| AURORA-CAPITAL- | aurora-v2 | public | 6.2 MB | 41 | Strongest demo/onboarding and behavioral assessment concepts; README lists major backend, database, AI and mobile features as unfinished. |
| AURORA_PROJECT | aurora-v2 | public | 6.5 MB | 2,085 | Strongest evidence-led research and risk foundation; 1,064 tests reported in current generated STATUS.md; no proven edge yet. |
| AURORA-CEO | aurora-v2 | private | 5.8 MB | 1,886 | Private governance/learning workspace, similar but not byte-identical to AURORA_PROJECT; README status figures are stale. |

## Comparative decision

| Dimension | Quant Platform | CAPITAL | PROJECT | CEO |
|---|---|---|---|---|
| Evidence and reproducible tests | Medium | Low | Strongest | Medium |
| Research/backtest discipline | Strong modules, caveats | Limited evidence | Strongest | Inherits much of PROJECT |
| Risk/execution separation | Partial | Early-stage | Strongest | Similar reference |
| Multi-asset breadth | Strong potential | Demo breadth | Catalogue + roadmap | Similar reference |
| Client UX/onboarding | Limited evidence | Strongest demo | Basic/demo | Not primary purpose |
| Security/operations | Needs remediation | Claims exceed demonstrated scope | Better documented, still needs production audit | Private workspace, docs need sync |
| Recommended role | Selective module source | UX/onboarding source | Primary engineering reference | Governance/education workspace |

## Important evidence and limitations

- AURORA_PROJECT current aurora_v2/docs/STATUS.md reports 1,064 green tests, 265 protected core-contract members, 335 instruments, 25 exchanges, 11 UI languages, 5 psychology categories and 7 portfolio models. These are repository-generated claims and must be reproduced in CI.
- Research documentation reports V1 proven-edge gate as 0/7. EURUSD walk-forward results include PF 1.11 on the hourly sample (115 OOS trades) and PF 0.42 on the daily sample (25 OOS trades), with deflated Sharpe 0.000. This is a research harness, not a proven profitable strategy.
- aurora-quant-platform/docs/REALITY_CHECK.md states that the REST/WebSocket API and executable broker bridges described in README are not fully implemented. The docker-compose file contains a hard-coded database password; remove it from tracked files/history where appropriate and rotate any real credential.
- AURORA-CAPITAL- README identifies JWT, user management, database integration, AI prediction, real-time data and several enterprise/mobile capabilities as roadmap items. Logs and __pycache__ artifacts exist in the repository and should be excluded from product releases.
- AURORA-CEO README uses older 64-test status figures. Establish one canonical generated status report and avoid divergence between public and private mirrors.

## Competitor benchmark

- **BlackRock Aladdin:** whole-portfolio operating platform and integrated multi-asset risk/analytics. NEXORA should learn common data language, risk workflows, scenario analysis and governance.
- **Addepar:** aggregation of complex holdings, flexible analysis, reporting and client portal. NEXORA should learn data normalization, look-through, ownership models and reporting.
- **Bloomberg PORT:** portfolio/risk analytics, attribution, stress scenarios, optimization and reporting. NEXORA should learn performance attribution and multi-factor risk views.
- **Charles River IMS:** front-to-back investment workflows, portfolio/risk, trading, compliance and post-trade operations. NEXORA should learn pre-trade controls, order lifecycle and reconciliation.
- **QuantConnect/LEAN:** hypothesis-driven research, backtesting, paper and live deployment with realistic fees/slippage and statistical validation. NEXORA should learn evidence gates and research reproducibility.
- **Interactive Brokers API:** programmatic market data, account monitoring and order routing. NEXORA should use broker APIs only behind a normalized adapter and independent risk gate.

## Recommendation

Use **AURORA_PROJECT / aurora-v2** as the primary engineering reference. Keep **AURORA-CEO** as the private governance and education workspace. Extract selected multi-asset/data/portfolio components from **aurora-quant-platform** only after code-level review. Rebuild the customer journey and behavioral questionnaire ideas from **AURORA-CAPITAL-** only after privacy, scientific validity and security review.

## NEXORA target

NEXORA is a new project baseline created under NEXORA/ in this private AURORA-CEO repository. It is not yet a separate GitHub repository. Its first files define the product charter, target architecture and decision record. No source code was copied or merged. The separate-repository creation endpoint is not available in the connected GitHub actions used for this task.

Initial rule: no live trading or customer capital exposure until independent research validation, paper execution, reconciliation, security review and jurisdiction-specific legal approval are complete.
