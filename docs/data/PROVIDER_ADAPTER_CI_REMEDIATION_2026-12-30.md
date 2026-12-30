# Provider Adapter CI Remediation — 2026-12-30

## Initial validation finding

The first NEXORA CI run on the initial adapter commit found one test-fixture defect:
`test_official_client_validates_input_before_network` supplied a duck-typed fake transport, while `OfficialMacroDataClient` intentionally requires the concrete hardened `HttpsJsonTransport` type.

## Correction

- Changed the test double to subclass `HttpsJsonTransport` without initializing network state and override `get_json` to fail if invalid inputs reach network I/O.
- Confirmed the live Eurostat HICP dataset's dimension identifier is `coicop18` (not generic `coicop`) and aligned the request builder and fixtures to the official dimension.
- Tightened World Bank nested country/indicator metadata validation to reject malformed objects rather than raising incidental attribute errors.
- Kept the transport allowlist, TLS verification, redirect rejection, response-size cap and deterministic fixtures.

## Corrected-head validation

Corrected PR head: `3ffee274811bce4f536b7d5b7962ba5dfa48f4fe`.

GitHub Actions PR run [52747447762](https://github.com/blindmoon2020/NEXORA/actions/runs/52747447762) completed successfully. Its event identifies the exact PR head above; the PR workflow checked out the corresponding merge commit `ed46741cde1ddbfff3f4f797247d0a0fc29dd098`.

Verified job evidence:
- Full test suite: **1,353 passed, 187 skipped, 2 warnings**.
- Focused P4 temporal/FX/Quant regression: **70 passed**.
- Provider contract tests, including the official macro adapters: **39 passed**.
- Dedicated PostgreSQL 16 Data Gateway job: server version `160016`; tenant-scope/retention integration test **1 passed**.
- All three PR workflow jobs (`test`, `portfolio-optimizer`, `data-gateway-postgres16`) completed successfully.
- Artifacts: `p4-temporal-fx-quant-evidence` (ID `18240100386`) and `data-gateway-postgres16-evidence` (ID `18239397964`).

The separate PostgreSQL 16 Integration workflow also completed successfully, but its outbox recovery instrumentation steps were skipped in that run; only its Data Gateway entitlement/tenant-isolation test ran. Do not interpret that workflow as a completed Worker recovery/soak drill.

## Skipped tests and limits

The general suite's 187 skips include PostgreSQL-dependent tests without a DSN in the general runner, optional dependencies, and local R2 tests without an endpoint. The dedicated PostgreSQL 16 Data Gateway job covers the specific integration test listed above; it does not replace the broader PostgreSQL, Worker, RLS or recovery test matrix.

No live provider requests are part of deterministic CI. Parser fixtures prove contract behavior against the checked-in fixtures, not continuous provider availability or production data correctness.

## Safety and rights boundary

The adapters remain read-only parser/client foundations. No PostgreSQL ingestion, production entitlement, customer display, redistribution, external-AI processing, execution pricing or live trading is enabled. ECB reference rates are not execution-grade prices. World Bank source/third-party rights remain series-specific. Eurostat series selection and provider-specific usage rights still require a documented rights review. FRED remains excluded pending exact series rights and eligibility review; no API key was collected or stored.

## Acceptance state

The corrected adapter code has a successful exact-PR-head CI run and dedicated PostgreSQL 16 Data Gateway evidence. PR #422 remains Draft and unmerged pending source-rights review and independent Security/Data review. P4 remains open and not accepted.
