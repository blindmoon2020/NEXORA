# Changelog

## 0.6.0 — 2026-12-06

- Completed capability-focused branch inventory and file-level review of the four source repositories.
- Added NEXORA-native verified instrument/venue registry; no unverified static instrument catalogue imported.
- Added pure RSS/Atom parsing and fail-closed calendar/event-risk decision contract; network fetching remains separate.
- Added equal-risk-contribution allocation with PSD validation and convergence verification.
- Added five mandate-aware portfolio profiles with visible suitability states; thresholds remain DESIGN-ONLY.
- Added optional CVXPY constrained minimum-variance optimizer with post-solver constraint verification.
- Added CSCV/PBO and Deflated Sharpe diagnostics with bounded, strict input validation.
- Added optional optimizer CI job while preserving a dependency-free base install.
- Recorded exact source refs, target files, source/target SHAs, branch decisions, rejection findings and remaining product backlog in `docs/FOUR_SOURCE_FILE_LEVEL_AUDIT_AND_TRANSFER_v0.6.0.md`.

## Limitations

This release is not production or regulatory certification. External identity/KYC, licensed market data, AI providers, broker services and production API infrastructure are not connected. The dashboard remains a prototype. Portfolio profiles and optimization are research/human-review foundations only; no investment edge or profitability is claimed. Live execution remains disabled.
