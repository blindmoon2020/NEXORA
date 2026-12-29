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


## Authenticated live API mode

The existing visual baseline and synthetic demo mode remain the default. To enable
live mode, the trusted hosting application must inject `window.NEXORA_RUNTIME`
before `api-client.js` runs:

```javascript
window.NEXORA_RUNTIME = {
  mode: "live",
  getAccessToken: async () => authSession.getAccessToken(),
  getTenantId: async () => authSession.getActiveTenantId()
};
```

The callbacks must be supplied by the approved authentication/OIDC host. The
dashboard does not read tokens from localStorage/sessionStorage, persist them,
or accept a tenant identifier from a user-editable field. Requests are same-origin,
read-only GETs with `Cache-Control: no-store` semantics and explicit tenant
authorization headers.

Currently connected live data:
- `GET /v1/portfolios?page_size=50`: authenticated tenant portfolio list.

Not yet exposed by the API:
- Portfolio positions/valuations and performance series.
- Risk metrics, stress results and Risk Gate decisions.
- Investor suitability, consent and human-review evidence.
- Research provenance, data-quality summaries, reports and audit records.

In live mode, unavailable modules are explicitly shown as unavailable; synthetic
values are not used as a fallback. No trading, order submission or portfolio
mutation is exposed by this adapter. This is an integration boundary, not a
production authentication deployment; the hosting OIDC provider and runtime
configuration still require independent security review.
