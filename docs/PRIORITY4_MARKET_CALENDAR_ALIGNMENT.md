# Priority 4 — Market Calendar and Valuation-Time Alignment

## Purpose

Multi-asset portfolios contain instruments trading on different exchanges and in different time zones. A common array index or matching sequence length does not prove that observations refer to comparable valuation times.

This component introduces an explicit contract between an approved calendar/data provider and NEXORA's return-panel builder.

## Contract

Each observation contains:
- `valuation_timestamp`: the canonical UTC valuation point for the portfolio risk run;
- `source_timestamp`: the actual UTC timestamp of the underlying market/FX observation;
- `value`: the simple return;
- `calendar_id`: the approved calendar/version identifier used to map the source observation.

The caller must provide an explicit, strictly increasing `expected_valuation_timestamps` grid. Every asset and FX series must match that exact grid. Source timestamps are preserved as provenance while the normalized return observations use the canonical valuation timestamps.

## Fail-closed rules

- Missing or extra valuation points are rejected.
- Duplicate or unordered valuation timestamps are rejected.
- Source timestamps later than valuation timestamps are rejected.
- Source timestamps must also be unique and strictly increasing within each series; out-of-order or reused source observations are rejected.
- Source observations older than the configured maximum age are rejected.
- Stale latest valuation grids are rejected.
- Calendar identifier changes within a series are rejected.
- No forward fill, interpolation, implicit timezone conversion, invented holiday calendar or silent timestamp shifting is performed.

## Boundary and limitation

This module does **not** implement exchange calendars or determine official market holidays/session closes. The expected valuation grid and calendar identifiers must come from an approved, versioned provider. A source timestamp may be earlier than the valuation point, subject to the explicitly configured maximum age. Risk policy owners must approve those age limits by asset class and use case.

## Verification

The CI tests use different source lags for U.S. equity, Japanese equity and FX observations, normalize them onto a common UTC valuation grid, and feed the normalized series into the base-currency return panel. These are deterministic contract tests; authorized market-calendar and real-data Staging validation remain outstanding.
