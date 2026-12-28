# NEXORA Web Demo v1

A dependency-free, static, responsive institutional dashboard concept using synthetic data only.

## Run locally

Open `index.html` in a modern browser. No build step, package installation, backend, credentials, API, market-data provider, analytics tracker or external runtime dependency is required.

The optional Google Fonts import in `styles.css` is progressive enhancement only; system fallbacks are defined. For fully offline rendering, remove the first `@import` line and the local font fallbacks remain active.

## Included

- Persian RTL and English LTR toggle.
- Responsive desktop, tablet and mobile navigation.
- Institutional dark design tokens and accessible semantic controls.
- Synthetic AUM, risk, instrument count, pending human reviews, portfolio chart and illustrative asset allocation.
- Risk Gate status, audit-style activity feed, and sample navigation.
- Clear synthetic-data / no-live-trading boundary.

## Safety boundary

All displayed figures, allocations, assets, dates and events are illustrative placeholders. The demo has no network calls, persistence, authentication, user data, live market feed, broker integration, order submission or investment recommendation. The export control only shows a local confirmation message and does not create or transmit a report.

This is a frontend design prototype, not a production client portal or a validated suitability/psychometric assessment.

## Manual smoke checklist

1. Open `index.html` in Chrome, Edge or Firefox.
2. Confirm Persian starts in RTL mode.
3. Switch to English and confirm LTR layout.
4. Use each navigation item; sample-page notices should appear.
5. Change chart period and confirm the illustrative series changes.
6. On a narrow viewport, open and close the navigation drawer.
7. Dismiss the synthetic-data notice.
8. Confirm no live API, external account, or trading action is available.
