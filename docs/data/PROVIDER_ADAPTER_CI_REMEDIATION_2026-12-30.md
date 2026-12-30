# Provider Adapter CI and Review Record — 2026-12-30

## Initial validation finding and correction

The first NEXORA CI run on the initial adapter commit found one test-fixture defect:
`test_official_client_validates_input_before_network` supplied a duck-typed fake transport, while `OfficialMacroDataClient` intentionally requires the concrete hardened `HttpsJsonTransport` type.

The correction:
- Changed the test double to subclass `HttpsJsonTransport` without initializing network state and override `get_json` to fail if invalid inputs reach network I/O.
- Confirmed the live Eurostat HICP dataset's dimension identifier is `coicop18` (not generic `coicop`) and aligned the request builder and fixtures to the official dimension.
- Tightened World Bank nested country/indicator metadata validation to reject malformed objects rather than raising incidental attribute errors.

## ECB SDMX-JSON parser review findings and fixes

A specification-based review found that the ECB parser incorrectly treated the second element in each observation array as the observation status. Under SDMX-JSON, values after the measure correspond to observation-level attributes in the order declared by `structure.attributes.observation`; when a coded attribute has a `values` code list, the observation element is an index into that list, not the status string itself.

Reference: SDMX technical field guide, observation values and attribute indexes:
https://docs.sdmx.org/latest/json/data_message/1_field_guide/

The implementation was corrected to:
- Locate the `OBS_STATUS` component by its declared ID, rather than assuming it is the first attribute.
- Calculate the observation-array offset after the declared measure(s).
- Resolve coded status indexes through the component's `values` code list.
- Reject out-of-range or malformed status indexes instead of persisting an incorrect status.
- Add a regression fixture where `DECIMALS` precedes `OBS_STATUS`, proving the parser does not mistake the decimals index for a status code.

A second specification check established that SDMX may omit the `measures` object when there is a single implicit `OBS_VALUE`. The parser now supports that valid representation while retaining validation for explicit measure metadata. A dedicated regression test covers the implicit-measure response.

## Exact-current-head CI evidence

Parser-fix head `56060d8525294a34f3a643fdb3673d7f3d375027` passed PR CI run [52749115333](https://github.com/blindmoon2020/NEXORA/actions/runs/52749115333), with all three jobs successful:
- Full suite: **1,355 passed, 187 skipped, 2 warnings**.
- Focused P4 temporal/FX/Quant regression: **70 passed**.
- Provider contract tests, including ECB/Eurostat/World Bank parsers: **41 passed**.
- Dedicated PostgreSQL 16 Data Gateway: server version `160016`; tenant-scope/retention integration **1 passed**.
- Artifacts: P4 evidence ID `18240790988`; PostgreSQL 16 Data Gateway evidence ID `18240126889`.

Dedicated Data Gateway PostgreSQL 16 workflow [52749106590](https://github.com/blindmoon2020/NEXORA/actions/runs/52749106590) also passed. PostgreSQL 16 Integration workflow [52749106415](https://github.com/blindmoon2020/NEXORA/actions/runs/52749106415) completed successfully and its Data Gateway entitlement/tenant-isolation test passed; its outbox recovery instrumentation, recovery-metric validation and worker evidence upload were skipped. This is not a Worker recovery/soak acceptance.

## Skipped tests and limits

The general suite's 187 skips include PostgreSQL-dependent tests without a DSN in the general runner, optional dependencies, and local R2 tests without an endpoint. Dedicated PG16 evidence covers only the specific Data Gateway integration test listed above; it does not replace the broader PostgreSQL, Worker, RLS or recovery test matrix.

The deterministic CI does not make live provider requests. Parser fixtures prove contract behavior against checked-in fixtures, not continuous provider availability or production data correctness. A separate bounded live smoke check remains a follow-up before any production-like ingestion.

## Safety and rights boundary

The adapters remain read-only parser/client foundations. No PostgreSQL ingestion, production entitlement, customer display, redistribution, external-AI processing, execution pricing or live trading is enabled. ECB reference rates are not execution-grade prices. World Bank source/third-party rights remain series-specific. Eurostat concrete series selection and provider usage rights still require documented review. FRED remains excluded pending exact series rights and eligibility review; no API key was collected or stored.

## Acceptance state

The parser correction has successful exact-current-head PR CI and dedicated PostgreSQL 16 Data Gateway evidence. PR #422 remains Draft and unmerged pending exact series-level source-rights review and independent Security/Data review. P4 remains OPEN / NOT ACCEPTED.


## Follow-on live smoke

The bounded live public-provider smoke was implemented and run after the parser fixes. It exposed and corrected the current ECB top-level SDMX-JSON envelope and World Bank `countryiso3code` handling; Eurostat live selection was set to `DE / RCH_A / TOTAL`. The exact code head `42b5219dff68a8e8020725f2d8c5fb976893dd91` passed all three live endpoint checks. See [Provider Live Read-only Smoke Evidence](PROVIDER_LIVE_SMOKE_2026-12-30.md) for run IDs, latest periods, sanitized artifact, corrective findings and limits.
