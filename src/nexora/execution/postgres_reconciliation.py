"""Independent Decimal-based reconciliation for PostgreSQL paper accounting."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
import hashlib
import json
from uuid import UUID, uuid4

from nexora.storage.postgres import PostgresTenantDatabase


_CASH_QUANTUM = Decimal("0.0000000001")
_QTY_QUANTUM = Decimal("0.000000000001")
_ZERO = Decimal("0")


def _decimal(value: object, name: str) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{name} is not a valid decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _cash(value: Decimal) -> Decimal:
    return value.quantize(_CASH_QUANTUM, rounding=ROUND_HALF_UP)


def _quantity(value: Decimal) -> Decimal:
    return value.quantize(_QTY_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    run_id: UUID
    status: str
    input_sha256: str
    expected_cash_base: Decimal
    observed_cash_base: Decimal
    cash_delta_base: Decimal
    expected_realized_pnl_base: Decimal
    observed_realized_pnl_base: Decimal
    expected_fees_paid_base: Decimal
    observed_fees_paid_base: Decimal
    expected_positions: dict[str, dict[str, str]]
    observed_positions: dict[str, dict[str, str]]
    break_codes: tuple[str, ...]


class PostgresPaperReconciliation:
    """Recompute paper balances from immutable fill facts, then persist an immutable run."""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    def reconcile_portfolio(
        self, *, bearer_token: str, tenant_id: str, now_ts: int,
        portfolio_id: UUID, cutoff_at: datetime | None = None,
    ) -> ReconciliationReport:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if not isinstance(portfolio_id, UUID):
            raise TypeError("portfolio_id must be a UUID")
        if cutoff_at is None:
            cutoff_at = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        if not isinstance(cutoff_at, datetime) or cutoff_at.tzinfo is None or cutoff_at.utcoffset() is None:
            raise ValueError("cutoff_at must be timezone-aware")
        cutoff_at = cutoff_at.astimezone(timezone.utc)
        trusted_now = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        if cutoff_at > trusted_now + timedelta(seconds=30):
            raise ValueError("cutoff_at cannot be materially in the future")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            required = {"paper_reconciliation:run", "paper_accounting:audit:read"}
            if not required.issubset(principal.scopes):
                raise PermissionError("paper_reconciliation:run and paper_accounting:audit:read scopes are required")

            account = connection.execute(
                """SELECT base_currency,cash_base,realized_pnl_base,fees_paid_base,last_executed_at
                   FROM nexora.paper_accounting_accounts
                   WHERE tenant_id=%s AND portfolio_id=%s
                   FOR SHARE""",
                (principal.tenant_id, portfolio_id),
            ).fetchone()
            if account is None:
                raise ValueError("paper accounting account was not found")
            base_currency, observed_cash_raw, observed_realized_raw, observed_fees_raw, last_executed_at = account

            opening = connection.execute(
                """SELECT payload->>'initial_cash_base'
                   FROM nexora.audit_events
                   WHERE tenant_id=%s AND event_type='paper_account.initialized'
                     AND payload->>'portfolio_id'=%s
                   ORDER BY occurred_at LIMIT 1""",
                (principal.tenant_id, str(portfolio_id)),
            ).fetchone()
            break_codes: list[str] = []
            if opening is None or opening[0] is None:
                opening_cash = _ZERO
                break_codes.append("missing_opening_cash_evidence")
            else:
                opening_cash = _cash(_decimal(opening[0], "initial_cash_base"))

            fills = connection.execute(
                """SELECT f.fill_id::text,f.order_id::text,f.execution_price,
                          f.executed_quantity,f.fee_amount,f.fee_currency,f.executed_at,
                          o.side,o.instrument_id::text,
                          af.contract_multiplier,af.price_fx_to_base,af.fee_fx_to_base,
                          aa.audit_sequence
                   FROM nexora.paper_fills f
                   JOIN nexora.paper_orders o
                     ON o.tenant_id=f.tenant_id AND o.order_id=f.order_id
                   LEFT JOIN nexora.paper_accounting_fills af
                     ON af.tenant_id=f.tenant_id AND af.fill_id=f.fill_id
                   LEFT JOIN nexora.paper_accounting_audit aa
                     ON aa.tenant_id=f.tenant_id AND aa.fill_id=f.fill_id
                   WHERE f.tenant_id=%s AND o.portfolio_id=%s
                   ORDER BY aa.audit_sequence NULLS LAST,f.executed_at,f.fill_id""",
                (principal.tenant_id, portfolio_id),
            ).fetchall()

            if last_executed_at is not None and last_executed_at > cutoff_at:
                break_codes.append("fills_exist_after_reconciliation_cutoff")
            if last_executed_at is not None and last_executed_at > datetime.fromtimestamp(now_ts, tz=timezone.utc):
                break_codes.append("future_accounting_timestamp")

            expected_cash = opening_cash
            expected_realized = _ZERO
            expected_fees = _ZERO
            positions: dict[str, tuple[Decimal, Decimal]] = {}
            canonical_fills: list[dict[str, str]] = []

            with localcontext() as ctx:
                ctx.prec = 50
                for row in fills:
                    (
                        fill_id, order_id, price_raw, quantity_raw, fee_raw,
                        fee_currency, executed_at, side, instrument_id,
                        multiplier_raw, price_fx_raw, fee_fx_raw, audit_sequence,
                    ) = row
                    canonical_fills.append({
                        "fill_id": fill_id, "order_id": order_id,
                        "execution_price": str(price_raw),
                        "executed_quantity": str(quantity_raw),
                        "fee_amount": str(fee_raw), "fee_currency": str(fee_currency),
                        "executed_at": executed_at.astimezone(timezone.utc).isoformat(),
                        "side": side, "instrument_id": instrument_id,
                        "contract_multiplier": str(multiplier_raw),
                        "price_fx_to_base": str(price_fx_raw),
                        "fee_fx_to_base": str(fee_fx_raw),
                        "audit_sequence": str(audit_sequence),
                    })
                    if executed_at > cutoff_at:
                        break_codes.append("fill_after_reconciliation_cutoff")
                    if audit_sequence is None:
                        break_codes.append("missing_accounting_audit_entry")
                    if multiplier_raw is None or price_fx_raw is None or fee_fx_raw is None:
                        break_codes.append("unaccounted_fill")
                        continue

                    price = _decimal(price_raw, "execution_price")
                    quantity = _decimal(quantity_raw, "executed_quantity")
                    fee = _decimal(fee_raw, "fee_amount")
                    multiplier = _decimal(multiplier_raw, "contract_multiplier")
                    price_fx = _decimal(price_fx_raw, "price_fx_to_base")
                    fee_fx = _decimal(fee_fx_raw, "fee_fx_to_base")
                    if side not in ("buy", "sell") or min(price, quantity, multiplier, price_fx, fee_fx) <= 0 or fee < 0:
                        break_codes.append("invalid_fill_accounting_input")
                        continue

                    signed_quantity = quantity if side == "buy" else -quantity
                    unit_cost = _cash(price * multiplier * price_fx)
                    fee_base = _cash(fee * fee_fx)
                    cash_delta = _cash(-signed_quantity * unit_cost - fee_base)
                    expected_cash = _cash(expected_cash + cash_delta)
                    expected_fees = _cash(expected_fees + fee_base)

                    old_quantity, old_cost = positions.get(instrument_id, (_ZERO, _ZERO))
                    new_quantity = _quantity(old_quantity + signed_quantity)
                    realized_delta = _ZERO
                    if abs(old_quantity) <= _QTY_QUANTUM:
                        average_cost = unit_cost
                    elif old_quantity * signed_quantity > 0:
                        average_cost = _cash(
                            (abs(old_quantity) * old_cost + abs(signed_quantity) * unit_cost)
                            / (abs(old_quantity) + abs(signed_quantity))
                        )
                    else:
                        closed_quantity = min(abs(old_quantity), abs(signed_quantity))
                        realized_delta = _cash(
                            closed_quantity * (unit_cost - old_cost)
                            * (Decimal(1) if old_quantity > 0 else Decimal(-1))
                        )
                        if abs(new_quantity) <= _QTY_QUANTUM:
                            new_quantity = _ZERO
                            average_cost = _ZERO
                        elif old_quantity * new_quantity < 0:
                            average_cost = unit_cost
                        else:
                            average_cost = old_cost
                    expected_realized = _cash(expected_realized + realized_delta)
                    if abs(new_quantity) <= _QTY_QUANTUM:
                        positions.pop(instrument_id, None)
                    else:
                        positions[instrument_id] = (new_quantity, average_cost)

            observed_cash = _cash(_decimal(observed_cash_raw, "observed_cash_base"))
            observed_realized = _cash(_decimal(observed_realized_raw, "observed_realized_pnl_base"))
            observed_fees = _cash(_decimal(observed_fees_raw, "observed_fees_paid_base"))
            cash_delta = _cash(observed_cash - expected_cash)
            if observed_cash != expected_cash:
                break_codes.append("cash_mismatch")
            if observed_realized != expected_realized:
                break_codes.append("realized_pnl_mismatch")
            if observed_fees != expected_fees:
                break_codes.append("fees_mismatch")

            observed_rows = connection.execute(
                """SELECT instrument_id::text,quantity,average_cost_base
                   FROM nexora.paper_accounting_positions
                   WHERE tenant_id=%s AND portfolio_id=%s
                   ORDER BY instrument_id""",
                (principal.tenant_id, portfolio_id),
            ).fetchall()
            expected_positions = {
                key: {"quantity": str(value[0]), "average_cost_base": str(value[1])}
                for key, value in sorted(positions.items())
            }
            observed_positions = {
                row[0]: {
                    "quantity": str(_quantity(_decimal(row[1], "observed_position_quantity"))),
                    "average_cost_base": str(_cash(_decimal(row[2], "observed_average_cost"))),
                }
                for row in observed_rows
            }
            if observed_positions != expected_positions:
                break_codes.append("position_mismatch")

            audit_row = connection.execute(
                "SELECT nexora.verify_paper_accounting_audit(%s)",
                (portfolio_id,),
            ).fetchone()
            if audit_row is None or audit_row[0] is not True:
                break_codes.append("accounting_audit_invalid")

            digest_material = {
                "tenant_id": principal.tenant_id,
                "portfolio_id": str(portfolio_id),
                "base_currency": str(base_currency).strip(),
                "cutoff_at": cutoff_at.isoformat(),
                "opening_cash": str(opening_cash),
                "fills": canonical_fills,
            }
            input_sha256 = hashlib.sha256(
                json.dumps(digest_material, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            ).hexdigest()
            break_codes = sorted(set(break_codes))
            status = "matched" if not break_codes else "break"
            run_id = uuid4()

            connection.execute(
                """INSERT INTO nexora.paper_reconciliation_runs
                   (tenant_id,run_id,portfolio_id,base_currency,cutoff_at,status,input_sha256,
                    expected_cash_base,observed_cash_base,cash_delta_base,
                    expected_realized_pnl_base,observed_realized_pnl_base,
                    expected_fees_paid_base,observed_fees_paid_base,
                    expected_positions,observed_positions,break_codes,created_by)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s)""",
                (
                    principal.tenant_id, run_id, portfolio_id, base_currency, cutoff_at,
                    status, input_sha256, expected_cash, observed_cash, cash_delta,
                    expected_realized, observed_realized, expected_fees, observed_fees,
                    json.dumps(expected_positions, sort_keys=True),
                    json.dumps(observed_positions, sort_keys=True),
                    json.dumps(break_codes), principal.subject,
                ),
            )

            return ReconciliationReport(
                run_id=run_id, status=status, input_sha256=input_sha256,
                expected_cash_base=expected_cash, observed_cash_base=observed_cash,
                cash_delta_base=cash_delta,
                expected_realized_pnl_base=expected_realized,
                observed_realized_pnl_base=observed_realized,
                expected_fees_paid_base=expected_fees,
                observed_fees_paid_base=observed_fees,
                expected_positions=expected_positions,
                observed_positions=observed_positions,
                break_codes=tuple(break_codes),
            )
