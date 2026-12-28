# NEXORA Institutional Web Design System v1

**Status:** Frontend prototype specification  
**Implementation:** `apps/demo-web/`  
**Data class:** Synthetic only  
**Production approval:** Not granted

## 1. Product experience principles

1. Evidence before opinion: show source, freshness, quality and uncertainty next to analytical outputs.
2. Risk before return: risk state and blocked actions must be visible, not hidden in settings.
3. Human accountability: pending reviews, approvals and decision ownership must be explicit.
4. Calm institutional clarity: dense information is grouped, not decorated; avoid gamification and trading-terminal noise.
5. Honest state communication: distinguish live, delayed, synthetic, stale, unavailable and unverified data.
6. Accessible by default: keyboard operation, semantic controls, visible focus, contrast and reduced-motion support.
7. Global-ready: all user-facing copy is keyed for localization; support RTL and LTR without duplicating page layouts.

## 2. Visual foundations

- **Primary canvas:** deep navy `#0B1220`.
- **Navigation surface:** `#0D1727`.
- **Cards:** `#111E30`; elevated surfaces `#15243A`.
- **Primary accent:** evidence/active state teal `#56D2BB`.
- **Caution:** amber `#E6BB72`.
- **Blocked / critical:** muted rose `#E28B9B`.
- **Informational:** blue `#8EB8EF`.
- **Typography:** Vazirmatn for Persian with DM Sans for Latin; robust system fallbacks.
- **Shape:** 8–16px radii, thin low-contrast borders, restrained shadows.
- **Density:** 4/8px spacing rhythm; desktop 12-column intent, tablet 8, mobile 4.

## 3. Core components

- App shell: sidebar, topbar, breadcrumb, language control.
- Metric card: label, value, semantic status and context.
- Notice strip: synthetic/data-quality/legal boundary.
- Chart panel: title, period control, explicit illustrative label and accessible text.
- Allocation panel: legend plus percentage values; color is never the only encoding.
- Risk control row: control, explanation, state and review ownership.
- Activity row: event, source/domain, timestamp and state.
- Status pill: success, pending review, blocked; never use color alone.
- Toast: local feedback only; no false claim of remote action.

## 4. Interaction rules

- Navigation is local demo state; it does not route to protected production services.
- Language toggle switches Persian RTL and English LTR.
- Chart period changes a static synthetic series.
- Export button is intentionally non-functional beyond a local demo message.
- No login, identity verification, investor onboarding, real suitability assessment, portfolio recommendation, broker, order, or live execution action exists in this prototype.

## 5. Responsive behavior

- Desktop: fixed left/right-aware sidebar, top navigation and two-column analytical panels.
- Tablet: compact sidebar and two-column metrics.
- Mobile: off-canvas navigation, stacked panels, touch-sized controls and reduced visual density.
- Layout direction is controlled by the document `dir` attribute; spacing uses logical CSS properties.

## 6. Localization

Initial implemented locales: Persian (`fa-IR`) and English (`en`). Translation keys are centralized in `apps/demo-web/app.js`. Future locale additions must include translated labels, date/number formatting, currency conventions, plural rules, accessibility names and layout review. Arabic must be separately tested for RTL shaping; do not assume Persian coverage proves Arabic readiness.

## 7. Security and privacy constraints

- Static assets only; no third-party JS, cookies, analytics, local storage, backend calls or credentials.
- No customer or personal data; all values are synthetic and explicitly labelled.
- No secrets or environment configuration.
- No real investor suitability or behavioral profiling in the demo.
- Production integration requires independent security review, authentication/authorization, tenant isolation, CSP/security headers, API contract validation, audit controls, privacy review and approved operational deployment.

## 8. Acceptance criteria for this prototype

- Static files load without a build tool or dependency installation.
- Persian RTL and English LTR are both usable.
- Responsive layouts cover desktop/tablet/mobile.
- Navigation, period switch, notice dismissal and local demo feedback work.
- No API or transaction network request is implemented.
- All financial figures are marked as synthetic/illustrative.
- Production-readiness is explicitly not claimed.

## 9. Institutional module information architecture

### Portfolio
- Mandate and portfolio-level summary, holdings table, asset-class exposure, cash and liquidity indicators.
- Each holding should expose instrument identity, currency, valuation timestamp, source, data-quality state and reconciliation status.
- Concentration and liquidity controls must be visible beside the position data.

### Risk Center
- Separate market, credit, liquidity, concentration, counterparty and operational risk views.
- VaR and Expected Shortfall are model outputs only when methodology, horizon, confidence level, data vintage and validation status are disclosed.
- Stress tests must state scenario assumptions, shocks, valuation methodology, limitations and reviewer status.
- Independent Risk Gate remains separate from portfolio recommendations and execution authority.

### Investor Profile & Suitability
- Versioned policy, purpose-limited consent, evidence provenance, review history and human decision ownership.
- Behavioral profiling must use validated, legally reviewed instruments and must not be presented as clinical or psychological diagnosis.
- No suitability result may be inferred from this synthetic interface.

### Research & Data Provenance
- Every analytical output should link to source identifiers, license/rights, observation time, ingestion time, transformations, quality checks and lineage.
- Distinguish stale, missing, delayed, synthetic, unverified and licensed data states.
- A source name alone is not proof of data rights or permission for storage/use.

### Reports, Audit & Access
- Audit events need immutable identifiers, actor/tenant context, UTC timestamps, event type, policy/version references and verifiable integrity evidence.
- Reports need scope, as-of time, source coverage, methodology and generation status.
- User administration needs least-privilege roles, tenant-scoped permissions, access reviews, revocation and human approval for privileged changes.

## 10. Current prototype implementation boundary

The demo implements static illustrative tables and state labels for Portfolio, Risk, Investor Suitability, Research, Reports/Audit and sample role views. It does not calculate portfolio risk, run stress models, assess investor suitability, verify source licenses, generate audit evidence, authenticate users, enforce permissions or create downloadable reports. All such production capabilities require backend contracts, independently validated services, authorization controls and reproducible evidence.

## 11. Browser acceptance

- Chromium browser tests cover each module, Persian RTL / English LTR, responsive mobile navigation, table overflow and the no-network synthetic-data boundary.
- Static contract tests remain complementary; they do not substitute for visual review, accessibility audit, cross-browser testing or production security testing.

 
## 12. Mobile application experience v1

The mobile UX prototype lives in `apps/demo-mobile/` and is a separate mobile-first surface rather than only a responsive shrink of the desktop web layout.

- Persistent bottom navigation: Overview, Portfolio, Risk, Suitability and Research.
- Compact portfolio snapshot, key holdings, liquidity indicators and concentration review.
- Risk summary, clearly illustrative stress scenarios, and visibly blocked / human-required Risk Gate states.
- Suitability policy version, consent and evidence status, with human review ownership shown as unresolved until a real workflow exists.
- Research source lineage, freshness and rights state; unverified rights must not be interpreted as permission to use data.
- Persian RTL / English LTR, safe-area padding, touch targets, keyboard focus and reduced-motion support.
- Synthetic-only data; no authentication, local persistence, API, market feed, broker, order or transaction action.

### Mobile acceptance boundary

Chromium tests cover the 390×844 mobile viewport, all five tabs, locale switching, active-tab semantics, page overflow, runtime errors and external requests. This does not constitute native Android/iOS acceptance. Native packaging, device matrix testing, offline/session behavior, biometric integration, push notifications, secure storage, accessibility audit and app-store release remain separate work requiring security and privacy design approval.

## 13. Design phase exit criteria

The web and mobile UX prototype design scope is considered implemented when:
1. Desktop and mobile prototypes are available as distinct surfaces.
2. All five core investment intelligence modules are navigable.
3. Persian RTL and English LTR work on both surfaces.
4. Synthetic-only / no-live-execution boundary is visible and tested.
5. Static contract and real Chromium browser tests pass on the exact PR head.
6. Visual review on actual desktop and mobile devices, accessibility audit, and independent UX / Security / Risk / Data / Compliance sign-off are recorded before production integration or merge approval.
