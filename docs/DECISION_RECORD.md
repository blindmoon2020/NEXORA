# NEXORA — Decision Record 0001

**Date:** 2026-12-05  
**Decision:** Use AURORA_PROJECT / aurora-v2 as the primary engineering reference; create NEXORA as a new product baseline in this private repository.  
**Status:** Accepted for architecture discovery; code migration not yet authorized.

## Context

Four owner-provided repositories were reviewed:
- aurora-quant-platform (public; main; 301 files)
- AURORA-CAPITAL- (public; aurora-v2; 41 files)
- AURORA_PROJECT (public; aurora-v2; 2,085 files)
- AURORA-CEO (private; aurora-v2; 1,886 files)

The repositories have different maturity profiles and should not be merged wholesale.

## Evidence informing the decision

- AURORA_PROJECT has a dedicated research core, risk/execution separation, walk-forward validation, PBO/PSR/DSR/MinBTL, decision journal and a current generated status report.
- Its current STATUS.md reports 1,064 passing tests, 335 instruments, 25 exchanges, 11 UI languages, 5 psychology categories and 7 portfolio models. These figures require CI reproduction before being treated as release evidence.
- The research documentation reports no proven strategy edge yet: V1 is 0/7 conditions, with EURUSD walk-forward profit factors of 1.11 (hourly study) and 0.42 (daily study), and deflated Sharpe 0.000.
- aurora-quant-platform has useful modular breadth but its REALITY_CHECK.md identifies gaps between README claims and implemented API/broker integration. Its docker-compose file contained a hard-coded database password; remove it from tracked files/history where appropriate and rotate any real credential.
- AURORA-CAPITAL- contains useful onboarding, UI and behavioral-assessment concepts, but its README lists several core SaaS/AI/database functions as future work. Logs and __pycache__ artifacts should not ship.
- AURORA-CEO is private and useful for governance and education, but its README status figures are stale relative to AURORA_PROJECT's current generated STATUS.

## Decision

1. AURORA_PROJECT is the source reference for research discipline, backtest methodology, risk/execution separation and audit ledger.
2. aurora-quant-platform is a selective source for data, multi-asset analytics and portfolio components after code-level review.
3. AURORA-CAPITAL- is a selective source for client journey, onboarding and behavioral-assessment ideas after scientific/privacy review.
4. AURORA-CEO remains the private governance, learning and management workspace.
5. NEXORA begins with architecture, contracts, security policy and test gates. No live trading is enabled.

## Consequences

Positive:
- One clear engineering baseline.
- Avoids carrying forward unsupported claims.
- Preserves customer experience and multi-asset ambitions without weakening risk controls.

Costs / open work:
- Code migration requires dependency, license, security and test review.
- AURORA_PROJECT's own strategy has no proven edge; product readiness and investment performance must not be conflated.
- New web/mobile product capabilities remain to be implemented and validated.
- Regulatory perimeter and licensing depend on launch jurisdiction and exact services.

## Revisit conditions

Revisit the source selection if a reproducible independent audit finds materially stronger tested capabilities in another repository, or if a migration cost/risk analysis changes the preferred base.
