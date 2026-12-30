# Provider Adapter CI Remediation — 2026-12-30

## Initial validation finding

The first NEXORA CI run on the initial adapter commit found one test-fixture defect:
`test_official_client_validates_input_before_network` supplied a duck-typed fake transport, while `OfficialMacroDataClient` intentionally requires the concrete hardened `HttpsJsonTransport` type. The implementation validation contract was correct; the test double did not satisfy the constructor contract.

## Correction

- Changed the test double to subclass `HttpsJsonTransport` without initializing network state and override `get_json` to fail if invalid inputs reach network I/O.
- Confirmed the live Eurostat HICP dataset's dimension identifier is `coicop18` (not generic `coicop`) and aligned the request builder and fixtures to the official dimension.
- Tightened World Bank nested country/indicator metadata validation to reject malformed objects rather than raising incidental attribute errors.
- Kept the transport allowlist, TLS verification, redirect rejection, response-size cap and deterministic fixtures.

## Validation state

- Initial full CI on commit `577d493c088c0b2dcf3022e0bce67c6efdec1f79`: 1,352 passed, 1 failed, 187 skipped. The single failure was the test-double mismatch described above.
- The initial PostgreSQL 16 dedicated integration jobs were still running when this remediation was prepared.
- Corrected branch head requires a fresh exact-head CI run. No success is claimed for the corrected code until GitHub Actions reports it.
- No live provider requests are part of deterministic CI.

## Safety boundary

The adapters remain read-only parser/client foundations. No PostgreSQL ingestion, production entitlement, customer display, redistribution, external-AI processing, execution pricing or live trading is enabled. FRED remains excluded pending exact series rights and eligibility review.
