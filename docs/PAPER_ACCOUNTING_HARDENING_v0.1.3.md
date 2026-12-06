# NEXORA Paper Accounting Hardening v0.1.3

## Delivered in this change
- Added a broker-free paper accounting primitive for cash, signed positions, weighted-average cost, realized P&L, and fees.
- Converts fill notional and fees into the account base currency using an explicit fill-time FX rate.
- Supports long and short positions, partial closes, full closes, and position reversals.
- Enforces finite positive quantity, price, multiplier and FX inputs; fees must be finite and non-negative.
- Applies fill identifiers idempotently and rejects out-of-order timestamps without silently sorting evidence.
- Added deterministic tests for average cost, realized P&L, short covering, FX conversion, fees, duplicate fills and invalid inputs.

## Accounting conventions
- Cash movement = -signed quantity × price × contract multiplier × FX-to-base - fee × FX-to-base.
- Position cost uses weighted-average entry cost in base currency.
- Realized P&L is calculated only on the quantity closed against the existing position.
- Fees are tracked separately and reduce cash; they are not double-subtracted from realized trading P&L.
- This is a research/paper accounting convention, not tax-lot accounting or a broker statement replica.

## Explicit limitations
- The primitive is not yet wired transactionally into SQLitePaperLedger; order/fill persistence and accounting state must be unified before end-to-end paper account certification.
- No financing, borrow costs, funding, dividends, coupons, corporate actions, settlement calendars, tax lots, FX spread, or stale-FX policy.
- FX conversion is caller-supplied; production must validate source, timestamp, currency pair direction, freshness and provenance.
- No live broker integration or live trading path is introduced.

## Verification
GitHub Actions is the required test runner. The PR acceptance report must state the exact tested commit SHA and observed test count. A successful run validates only the tested revision and included test suite.
