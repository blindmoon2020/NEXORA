# NEXORA
## Institutional Portfolio Intelligence

**Evidence before opinion. Risk before return. Decisions with accountability.**

**Turn fragmented financial-market evidence into explainable, risk-aware, auditable investment decisions.**

NEXORA is a research-first, risk-centric, multi-asset portfolio intelligence platform being built for institutional investment teams, investment firms and funds. It connects governed market data, specialist research, investor suitability, portfolio construction, independent risk controls and decision-to-accounting audit trails in one coherent workflow.

> **Development status:** NEXORA v0.8.2 contains research, portfolio, data-governance and Stage 1 security foundations, portfolio and data-governance foundations. It is not a production-certified investment service. External identity/KYC, licensed market-data, AI-model, broker and production API services are not yet connected. The web dashboard remains a prototype. Paper trading is the default; live execution is disabled. No investment return or profitability is promised.

## Why NEXORA

Investment teams often work across fragmented data providers, research tools, risk systems, spreadsheets and operational workflows. NEXORA is designed to make the chain from evidence to decision more coherent and reviewable:

- **Evidence-first intelligence:** preserve source, timestamp, quality, entitlement, assumptions, uncertainty and conflicting observations.
- **Independent Risk Gate:** risk controls can reject an AI or portfolio recommendation; return targets cannot override suitability or risk limits.
- **Suitability-led portfolios:** consider risk capacity and tolerance, objectives, horizon, knowledge, experience and liquidity needs.
- **Governed specialist AI:** route bounded tasks to specialist models with privacy controls, lineage, evaluation, cost/latency budgets and human oversight.
- **Reproducible quantitative research:** pre-registration, point-in-time data, embargoed walk-forward validation, CSCV/PBO, Deflated Sharpe diagnostics and explicit transaction-cost assumptions.
- **Constrained portfolio research:** five visible mandate-aware profile archetypes, equal-risk-contribution allocation and optional minimum-variance optimization for authorized human review.
- **Decision-to-accounting traceability:** connect approvals, paper orders, fills, accounting, reconciliation and audit evidence.
- **Global by design:** architecture planned for Persian, English, Arabic, French, Russian, Turkish, Spanish, Italian, Japanese and Chinese.

## Product workflow

1. **Protect and authorize** — identity, tenant isolation, access controls and data-egress policy.
2. **Onboard responsibly** — KYC/KYB and jurisdiction-aware compliance controls where applicable.
3. **Understand the investor** — suitability, objectives, liquidity and risk profile.
4. **Govern the evidence** — licensed data ingestion, provenance, freshness, instrument metadata and quality.
5. **Research with controls** — specialist analytics, evidence governance, event-risk controls and reproducible research.
6. **Construct and challenge portfolios** — constraints, risk budgets, scenarios and independent Risk Gate.
7. **Approve and reconcile** — human approval, paper execution, accounting and audit.
8. **Explain and report** — institutional web/API/mobile experience and localization.

## Competitive strategy

NEXORA will benchmark leading capabilities across institutional portfolio platforms, investment-management systems, market-data and risk analytics, wealth reporting, advisor workflows and private-market platforms. It will learn from proven strengths rather than copy products wholesale.

Our differentiation hypotheses are:
- transparent, source-linked evidence and explicit data conflicts;
- correlation-aware multi-agent analysis rather than naive model voting;
- suitability as a hard portfolio constraint;
- an independent, explainable Risk Gate;
- reproducible research with realistic costs, PBO/DSR controls and honest negative results;
- end-to-end decision, execution and accounting auditability;
- regional-first delivery with a ten-language architecture.

These are product objectives to validate with customers and independent testing—not claims that NEXORA currently outperforms competitors. See [the competitive differentiation strategy](docs/COMPETITIVE_DIFFERENTIATION_STRATEGY_v0.5.9.md).

## Production-readiness roadmap

The roadmap prioritizes security and compliance gates, then licensed data and validated suitability, research/AI and portfolio risk, paper operations, and finally controlled institutional pilots. A stage is not marked production-ready merely because code or a passing unit test exists.

See [Production Readiness Plan v0.5.9](docs/PRODUCTION_READINESS_PLAN_v0.5.9.md), [the eight-stage backlog v0.5.8](docs/EIGHT_STAGE_PRODUCTION_BACKLOG_v0.5.8.md), [the four-source transfer audit v0.6.0](docs/FOUR_SOURCE_FILE_LEVEL_AUDIT_AND_TRANSFER_v0.6.0.md), and [the seven-workstream delivery plan](docs/SEVEN_WORKSTREAMS_DELIVERY_PLAN_v0.8.2.md).

## Languages

The platform architecture is required to support:

| Language | Locale | Layout |
|---|---|---|
| فارسی | `fa-IR` | RTL |
| English | `en` | LTR |
| العربية | `ar` | RTL |
| Français | `fr` | LTR |
| Русский | `ru` | LTR |
| Türkçe | `tr` | LTR |
| Español | `es` | LTR |
| Italiano | `it` | LTR |
| 日本語 | `ja` | LTR |
| 中文 | `zh-Hans` / `zh-Hant` | LTR |

Localization includes more than translated menus: dates, numbers, currencies, calendars, fonts, search, charts, PDFs, accessibility, RTL/LTR behavior and specialist-reviewed financial/legal terminology. Chinese simplified and traditional variants must be configurable. Locale support does not imply that every translation is already complete.

## Who we are building for

**Initial design-partner focus:** small and medium-sized investment firms and funds in the Middle East, followed by a controlled expansion toward Europe subject to jurisdiction-specific legal, data and operational review.

We are looking for institutional design partners willing to participate in a limited, paper-only pilot. The pilot will assess data quality, suitability, risk controls, explainability, security, operational reliability and workflow value. No customer assets will be traded live as part of this development-stage pilot.

## Roadmap principles

- Security and customer-data protection first.
- Risk management before return optimization.
- AI may recommend; the independent Risk Gate may reject.
- Sensitive actions require authenticated human approval.
- Paper trading is the default; live execution remains disabled until independent approval.
- No unsupported profitability, performance or regulatory-compliance claims.
- Original AURORA repositories remain separate and unchanged; NEXORA is the product source of truth.
- Material decisions must be auditable and reproducible.

## Current status

- Product version: **0.8.2** (PR #23 merged; see changelog for scope and limitations).
- Four-source capability-file review and selective transfer are closed in PR #21. Post-merge CI run #47643836393 passed: 165 base tests passed, 2 optional tests skipped in the base job, and 6 optimizer tests passed in the optional job.
- Instrument registry, RSS/Atom parser, event-risk gate, ERC allocation, five profile assessment, optional constrained optimizer and overfitting diagnostics are implemented in main.
- External identity/KYC, licensed data, AI providers, broker and production API services are not connected.
- The dashboard remains a prototype; live execution is disabled.
- Test counts are published only against the exact successful GitHub Actions run and commit; no unverified test result is claimed here.

## Repository map

- `src/nexora/` — NEXORA application packages.
- `tests/` — automated tests.
- `docs/` — architecture, audit, governance, production readiness and release records.
- `education/` — only approved/finalized education material mirrored from AURORA-CEO under its separate governance process.

## Build and test

Requires Python 3.10+.

```bash
python -m pip install -e ".[dev]"
pytest
```

The optional constrained optimizer can be installed with:

```bash
python -m pip install -e ".[dev,portfolio]"
pytest tests/test_portfolio_optimizer.py
```

## Customer and contributor engagement

Institutional investment firms and funds interested in a controlled design-partner discussion can open a GitHub Discussion/Issue describing their workflow, asset coverage, data constraints, reporting needs and security requirements. Do not post confidential customer data, credentials, personal information or account identifiers in public issues.

## Disclaimer

NEXORA is a software development project and decision-support platform in development. It is not a guarantee of investment performance, a substitute for regulated professional advice, or authorization to execute transactions. Availability, regulatory status, data rights and investment suitability must be assessed for each jurisdiction and use case.
