-- Approval identity, signed evidence and portfolio/instrument target are already
-- protected by the existing human-approval immutability trigger installed by the
-- earlier approval migration. PostgreSQL integration evidence confirmed that this
-- trigger rejects target mutation under the runtime role with SQLSTATE P0001.
--
-- Do not install a second BEFORE UPDATE/DELETE trigger here: trigger ordering made
-- the redundant guard unreachable and obscured the authoritative constraint/error.
-- Keep migration 0018 as an explicit, checksum-tracked verification boundary; the
-- existing trigger remains the sole database enforcement mechanism.

SELECT 1;
