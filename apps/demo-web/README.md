# NEXORA Web Demo v1

A dependency-free static institutional portfolio interface using synthetic data only.

## Run locally

Open `index.html` in a modern browser. No build step, package installation, backend, credentials, API, market-data provider, analytics tracker or external runtime dependency is required.

All assets are local. Typography uses system fallbacks; no remote font or runtime asset is requested.

## Included screens

- Overview: illustrative AUM, portfolio mix, risk controls and activity.
- Portfolio: sample holdings, asset classes, weights, valuations and portfolio controls.
- Risk Center: illustrative VaR / Expected Shortfall metrics, stress scenarios and independent Risk Gate states.
- Investor Suitability: synthetic profile dimensions, consent and evidence status, human-review workflow.
- Research: source register, data-quality/freshness indicators and transformation lineage.
- Reports & Audit: synthetic event trail, report inventory and role/access matrix.
- Security & settings: navigation placeholder retained for future dedicated administration design.
- Persian RTL and English LTR; responsive desktop, tablet and mobile navigation.

## Browser validation

The CI workflow runs static contract checks and real Chromium browser tests using Playwright. The browser suite verifies page navigation, locale direction, responsive mobile navigation, rendered data tables and the synthetic-only boundary.

## Safety boundary

Every displayed figure, asset, profile, source, user, event, hash and scenario is illustrative. The demo has no network calls, persistence, authentication, user data, live market feed, broker integration, order submission, suitability decision, psychometric inference or investment recommendation. Local demo controls do not save or transmit information.

This is a UX prototype, not a production client portal or a validated suitability assessment. Production integration requires independent security, privacy, data, risk, accessibility and operational acceptance.

## Manual smoke checklist

1. Open `index.html` in Chrome, Edge or Firefox.
2. Confirm Persian starts in RTL mode and switch to English LTR.
3. Visit Portfolio, Risk, Investor, Research and Reports from the sidebar.
4. Inspect the holdings and audit tables; horizontally scroll on narrow screens.
5. At a mobile viewport, open and close the navigation drawer.
6. Confirm all displayed content is marked synthetic / illustrative.
7. Confirm there is no login, external API, account connection or trading action.

## Mobile app UX prototype

A separate mobile-first interface is available in `../demo-mobile/`. It provides a persistent bottom navigation for Overview, Portfolio, Risk, Suitability and Research, with Persian RTL / English LTR support. It is a web-based interaction prototype, not a native Android or iOS build. See `apps/demo-mobile/README.md` for its safety boundary and local run instructions.
