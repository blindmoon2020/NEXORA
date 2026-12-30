# Provider Live Read-only Smoke Evidence — 2026-12-30

## Scope and safety

A bounded live smoke check was added for the official public endpoints already represented by NEXORA's read-only adapters. It makes HTTPS GET requests only and does not write to PostgreSQL, store raw provider payloads, persist observation values, use API keys, or initiate execution.

The workflow has `contents: read`, uses checkout with `persist-credentials: false`, and has no provider secrets. The smoke report records provider status, observation count, latest period and sanitized exception type/detail only.

## Exact-head successful live run

- Branch: `feat/p4-official-provider-adapters-2026-12-30`
- Exact head: `42b5219dff68a8e8020725f2d8c5fb976893dd91`
- Workflow: [NEXORA Provider Live Read-only Smoke — run 52751245682](https://github.com/blindmoon2020/NEXORA/actions/runs/52751245682)
- Result: **success**, all three official providers passed.
- Run time: `2026-12-30T12:36:20Z`
- Artifact: [provider-live-smoke, ID 18240619681](https://github.com/blindmoon2020/NEXORA/actions/runs/52751245682/artifacts/18240619681)
- Artifact SHA-256: `e5bfb08662805149e2c6e1628d0d9c627779c7955f8d96f6e3792671fa2ea081`

| Provider | Request scope | Observations | Latest period | Result |
|---|---|---:|---|---|
| ECB | `EXR/D.USD.EUR.SP00.A`, last 10 | 10 | 2026-12-29 | PASS |
| Eurostat | `prc_hicp_minr`, DE / RCH_A / TOTAL, since 2024-01 | 35 | 2026-11 | PASS |
| World Bank | WDI `NY.GDP.MKTP.CD`, DEU, 2020–2026 | 6 | 2025 | PASS |

Freshness guards: ECB 14 calendar days; Eurostat 180 days; World Bank annual GDP 5 years. Future periods and empty observations fail closed. The smoke report explicitly records `database_writes=false`, `source_payloads_persisted=false`, and `observation_values_in_report=false`.

## Live-response defects discovered and fixed

The initial live request surfaced three implementation mismatches; these are recorded rather than hidden:

1. **ECB SDMX-JSON envelope:** the current ECB REST response has top-level `dataSets` and `structure`, rather than the nested `data` object assumed by the first parser. The parser now accepts the current top-level shape and the nested envelope variant. The actual observation dimension and attribute metadata are still parsed and validated.
2. **Eurostat ECOICOP 2 category:** the live `prc_hicp_minr` endpoint accepts the current all-items category `TOTAL`, not the legacy `CP00` code used in the first smoke configuration. The live smoke now uses `TOTAL`.
3. **World Bank country identifiers:** the World Bank V2 observation's `country.id` is not the ISO-3 code supplied in the request. The parser now validates the explicit `countryiso3code` field against the requested ISO-3 code, while still requiring the nested country metadata object.

The initial smoke run failed closed and uploaded a sanitized failure artifact; the corrected run above passed. The parser and fixture corrections are included in the exact-head CI below.

## Exact-head automated test evidence

- PR CI [run 52751253751](https://github.com/blindmoon2020/NEXORA/actions/runs/52751253751): all three jobs successful on the exact head above.
- Full test suite: **1,360 passed, 187 skipped, 2 warnings**.
- Focused P4 temporal / FX / Quant regression: **70 passed**.
- Provider contract tests: **42 passed**.
- Dedicated PostgreSQL 16 Data Gateway: `server_version_num=160016`; tenant-scope / retention integration **1 passed**.
- Push CI [run 52751245712](https://github.com/blindmoon2020/NEXORA/actions/runs/52751245712): all three jobs successful.
- PostgreSQL 16 Integration [run 52751245867](https://github.com/blindmoon2020/NEXORA/actions/runs/52751245867): workflow success; its Outbox recovery instrumentation, recovery-metric validation and worker evidence upload were skipped. This is not a Worker recovery / soak acceptance.

Test artifacts:
- P4 test evidence ID `18240793913`, SHA-256 `1b0df1ef88c82638c9be02e858372d4747cfd5dc5e8fc142b11f098c89bde6b6`.
- PostgreSQL 16 Data Gateway evidence ID `18240103954`, SHA-256 `1e87af6bc201c0de0ae4f040899984d89594f9cc60d68665e7b777666ac21b90`.

The two warnings include an existing Python invalid-escape SyntaxWarning in `src/nexora/testing/recovery_metrics.py:387`; this smoke task did not modify that file.

## Interpretation and limits

This is evidence that the three selected public endpoints were reachable and their current responses passed the adapters' schema and freshness checks at the recorded run time. It does not prove continuous availability, full dataset correctness, data licence eligibility, redistribution rights, customer display permission, or production suitability.

ECB rates remain research/reference-only and must not be used as execution prices. No provider data has been ingested into production or exposed to customers. FRED remains excluded; no API key was collected or stored.

## Acceptance

PR #422 remains Draft and unmerged. P4 remains **OPEN / NOT ACCEPTED** pending exact series-level source-rights review and independent Security/Data review. The live smoke is a technical connectivity and parser check only, not a rights approval or independent certification.
