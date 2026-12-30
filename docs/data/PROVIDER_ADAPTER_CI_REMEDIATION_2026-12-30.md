# Provider Adapter CI and Review Record — 2026-12-30

## Initial validation finding and correction

The first NEXORA CI run on the initial adapter commit found one test-fixture defect:
`test_official_client_validates_input_before_network` supplied a duck-typed fake transport, while `OfficialMacroDataClient` intentionally requires the concrete hardened `HttpsJsonTransport` type.

The correction:
- Changed the test double to subclass `HttpsJsonTransport` without initializing network state and override `get_json` to fail if invalid inputs reach network I/O.
- Confirmed the live Eurostat HICP dataset's dimension identifier is `coicop18` (not generic `coicop`) and aligned the request builder and fixtures to the official dimension.
- Tightened World Bank nested country/indicator metadata validation to reject malformed objects rather than raising incidental attribute errors.

## Exact-head CI evidence before the latest parser review fixes

Adapter head `b65a740b9e45a1752543c23b472e94ce1090a195` passed PR CI run [52748451901](https://github.com/blindmoon2020/NEXORA/actions/runs/52748451901):
- Full suite: **1,353 passed, 187 skipped, 2 warnings**.
- Focused P4 temporal/FX/Quant regression: **70 passed**.
- Provider contract tests: **39 passed**.
- Dedicated PostgreSQL 16 Data Gateway: server version `160016`; tenant-scope/retention integration **1 passed**.
- All three PR jobs (`test`, `portfolio-optimizer`, `data-gateway-postgres16`) completed successfully.
- Artifacts: P4 evidence ID `18239751795`; PostgreSQL 16 Data Gateway evidence ID `18240385626`.

The separate PostgreSQL 16 Integration workflow [52748444659](https://github.com/blindmoon2020/NEXORA/actions/runs/52748444659) completed successfully, but its outbox recovery instrumentation, recovery-metric validation and worker evidence upload were skipped. This is not a Worker recovery/soak acceptance.

## Parser review findings: ECB SDMX-JSON

A specification-based review found that the ECB parser incorrectly treated the second element in each observation array as the observation status. Under SDMX-JSON, values after the measure correspond to observation-level attributes in the order declared by `structure.attributes.observation`; when a coded attribute has a `values` code list, the observation element is an index into that list, not the status string itself.

Reference: SDMX technical field guide, observation values and attribute indexes:
https://docs.sdmx.org/latest/json/data_message/1_field_guide/

The implementation now:
- Locates the `OBS_STATUS` component by its declared ID, rather than assuming it is the first attribute.
- Calculates the observation-array offset after the declared measure(s).
- Resolves coded status indexes through the component's `values` code list.
- Rejects out-of-range or malformed status indexes instead of persisting an incorrect status.
- Adds a regression fixture where `DECIMALS` precedes `OBS_STATUS`, proving the parser does not mistake the decimals index for a status code.

A second specification check established that SDMX may omit the `measures` object when there is a single implicit `OBS_VALUE`. The parser now supports that valid representation while retaining validation for explicit measure metadata. A dedicated regression test covers the implicit-measure response.

These fixes and tests are on the current PR branch. **Fresh exact-head CI for the parser fixes is pending; no passing result is claimed for those changes until the current head's workflow completes.**

## Skipped tests and limits

The general suite's 187 skips include PostgreSQL-dependent tests without a DSN in the general runner, optional dependencies, and local R2 tests without an endpoint. Dedicated PG16 evidence covers only the specific Data Gateway integration test listed above; it does not replace the broader PostgreSQL, Worker, RLS or recovery test matrix.

No live provider requests are part of deterministic CI. Parser fixtures prove contract behavior against checked-in fixtures, not continuous provider availability or production data correctness.

## Safety and rights boundary

The adapters remain read-only parser/client foundations. No PostgreSQL ingestion, production entitlement, customer display, redistribution, external-AI processing, execution pricing or live trading is enabled. ECB reference rates are not execution-grade prices. World Bank source/third-party rights remain series-specific. Eurostat concrete series selection and provider usage rights still require documented review. FRED remains excluded pending exact series rights and eligibility review; no API key was collected or stored.

## Acceptance state

PR #422 remains Draft and unmerged pending fresh exact-head CI for the parser corrections, exact series-level source-rights review, and independent Security/Data review. P4 remains OPEN / NOT ACCEPTED.
