# NEXORA Local Staging Web Platform — Engineering Plan

**Status:** IN PROGRESS — isolated development branch  
**Branch:** `feature/nexora-local-staging-platform`  
**Base:** `main` at `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`  
**Related P5 work:** PR #427 remains separate, Draft, open and unmerged.

## 1. Objective

Build the NEXORA web workspace as a local-first experimental interface to the existing platform services. The website is a product interface for NEXORA, not a separate product or a replacement for the platform roadmap.

The first deployment target is the owner's local Windows environment. Online staging is a later gate and must not be assumed available.

## 2. Source inspection baseline

The inspected `main` branch contains a static Persian RTL dashboard in `web/index.html`, `web/app.js` and `web/styles.css`. Its current interactions are client-side navigation and a local-only illustrative Risk Gate denial. It does not yet call a backend API and explicitly states that live data and order execution are not connected.

The Python project is packaged from `src/nexora`; the base dependency list is intentionally small and does not include a web framework. Existing modules include data, execution, governance, intelligence, operations, portfolio, research, risk, runtime, security, storage and suitability. Existing free staging assets are under `ops/staging/free`.

## 3. Non-negotiable boundaries

- Do not modify `main`, PR #427, or the P5 audit branch as part of this work.
- Do not merge this branch without review and approval.
- Do not connect a broker or enable live execution.
- Do not use real investor/client information; use synthetic tenants and synthetic portfolios.
- Do not put API keys, credentials, database URLs, tokens or private data in Git, browser code, logs or artifacts.
- Do not call sample/demo values live market data. Every displayed data point must expose provider, observation time, retrieval time, freshness and quality state.
- Reject missing, malformed, stale or unverified data at the service boundary; the UI must show an explicit unavailable/degraded state.
- No paid service, billing activation, paid data entitlement or external hosting is assumed.
- P2 production acceptance and P5 independent/security/operations acceptance remain separate platform gates. The web interface must not bypass them.

## 4. Target architecture

1. **Browser UI:** existing accessible Persian RTL interface, progressively enhanced and responsive.
2. **Local API adapter:** a small Python HTTP application exposing read-only, allowlisted endpoints first. The exact framework and dependency decision must follow inspection of existing service contracts and local runtime constraints.
3. **Application services:** call existing NEXORA modules through explicit adapters; do not duplicate portfolio, risk or data-quality business rules in JavaScript.
4. **Data providers:** public/free sources only where their access and reuse terms permit. Provider adapters must label delayed/historical data accurately. Credentials remain server-side in local environment variables.
5. **Persistence:** no new persistent investor data store in the first UI milestone. Use synthetic fixtures and existing tested storage contracts only where appropriate.
6. **Audit:** read-only display initially. Mutating actions require authorization, tenant context, idempotency, audit evidence and human approval as applicable.

## 5. Incremental delivery gates

### W0 — Baseline and local environment
- Confirm current repository head, branch isolation and existing UI/API contracts.
- Determine Windows runtime prerequisites and provide a no-cost local run path.
- Record exact commands and observed versions; do not assume Docker is installed.

### W1 — Safe API skeleton
- Add a local-only API entry point and health/readiness endpoints.
- Bind to loopback by default; reject non-local access unless explicitly configured.
- Add strict response schemas, bounded payloads, security headers and safe error handling.
- Add unit and HTTP integration tests.

### W2 — Dashboard connection
- Replace static status claims with API-backed health and capability states.
- Keep all unavailable services visibly unavailable.
- Add provider/data provenance panels and service diagnostics.
- No portfolio mutation or execution actions.

### W3 — Public data and data quality
- Integrate approved public/free macroeconomic series through server-side adapters.
- Persist provider, series ID, unit, frequency, observation date, retrieved-at, revision/quality metadata and source terms.
- Test timeout, malformed payload, stale data, provider outage, rate limits and reproducibility.

### W4 — Research, portfolio and Risk Gate read-only views
- Connect only existing tested calculations and services.
- Display inputs, assumptions, timestamps and limitations.
- Synthetic tenants only; no suitability decisions for real people.

### W5 — Paper execution and audit visibility
- Read-only order/fill/reconciliation views first.
- Any paper action requires explicit authorization, tenant isolation, idempotency and immutable audit trail.
- Live execution remains disabled.

### W6 — Local soak and defect closure
- Run repeatable smoke, regression, security and recovery tests.
- Capture uptime, request/error counts, latency percentiles, provider freshness, worker/recovery signals and audit consistency.
- Start a 30-day observation period only after W0–W5 exit criteria are met. Report actual observation duration; do not claim a 30-day test early.

### W7 — Online staging decision
- Only after local acceptance, evaluate a free/approved online staging host, threat model, secret handling, TLS, backup, monitoring and data entitlement.
- No billing or paid service activation without explicit approval.

## 6. Initial acceptance criteria

- Local UI and API start with documented commands on the owner's actual Windows environment.
- Health endpoint returns truthful component status; no fabricated green state.
- Browser never receives provider secrets or database credentials.
- API is loopback-only by default.
- Unit, integration, browser and security checks pass on the exact branch commit.
- Failure modes are fail-closed and visible.
- No live order endpoint exists in the initial release.
- README and master roadmap link to this plan and state actual progress.

## 7. Open environment questions to verify

- Windows version and current Python version on the machine used for NEXORA.
- Whether Git and a local PostgreSQL 16 instance are available.
- Whether Docker/Podman is available (not required for the first static UI/API smoke).
- Available free disk space and preferred working directory (C: or D:).

## 8. Relationship to the master roadmap

This work advances the Web/API interface module while depending on Data Gateway, Security, Tenant Isolation, Portfolio, Independent Risk Gate and Paper Execution. It does not close P1, P2, P3, P5 or any production gate. Platform priorities and unresolved findings remain authoritative in the master roadmap.
