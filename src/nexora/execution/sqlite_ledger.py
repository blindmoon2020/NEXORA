"""Transactional SQLite paper ledger; deliberately has no broker connectivity."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from .orders import Fill, Order, OrderStatus, apply_fill as apply_order_fill
from .accounting import AccountingFill, AccountingState, apply_accounting_fill, validate_accounting_fill


class SQLitePaperLedger:
    def __init__(self, path: str | Path, *, initial_cash_base: float = 0.0):
        import math
        if isinstance(initial_cash_base, bool) or not isinstance(initial_cash_base, (int, float)) or not math.isfinite(float(initial_cash_base)):
            raise ValueError("initial_cash_base must be finite")
        self.path = str(path)
        self.initial_cash_base = float(initial_cash_base)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_orders (
                order_id TEXT PRIMARY KEY, payload TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_fills (
                fill_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, payload TEXT NOT NULL,
                FOREIGN KEY(order_id) REFERENCES paper_orders(order_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_accounting_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), payload TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_accounting_fills (
                fill_id TEXT PRIMARY KEY, payload TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_accounting_audit (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, fill_id TEXT NOT NULL UNIQUE,
                event_hash TEXT NOT NULL, payload TEXT NOT NULL,
                previous_hash TEXT NOT NULL DEFAULT '', chain_hash TEXT NOT NULL DEFAULT '')""")
            db.execute(
                "INSERT OR IGNORE INTO paper_accounting_state(singleton,payload) VALUES(1,?)",
                (self._encode_accounting_state(AccountingState(cash_base=self.initial_cash_base)),),
            )
            self._migrate_audit_chain(db)
            db.execute("""CREATE TRIGGER IF NOT EXISTS paper_accounting_audit_no_update
                BEFORE UPDATE ON paper_accounting_audit
                BEGIN SELECT RAISE(ABORT, 'paper accounting audit is append-only'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS paper_accounting_audit_no_delete
                BEFORE DELETE ON paper_accounting_audit
                BEGIN SELECT RAISE(ABORT, 'paper accounting audit is append-only'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS paper_accounting_fills_no_update
                BEFORE UPDATE ON paper_accounting_fills
                BEGIN SELECT RAISE(ABORT, 'paper accounting fills are append-only'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS paper_accounting_fills_no_delete
                BEFORE DELETE ON paper_accounting_fills
                BEGIN SELECT RAISE(ABORT, 'paper accounting fills are append-only'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS paper_fills_no_update
                BEFORE UPDATE ON paper_fills
                BEGIN SELECT RAISE(ABORT, 'paper fills are append-only'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS paper_fills_no_delete
                BEFORE DELETE ON paper_fills
                BEGIN SELECT RAISE(ABORT, 'paper fills are append-only'); END""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level="IMMEDIATE")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _encode_order(order: Order) -> str:
        return json.dumps({
            "order_id": order.order_id, "symbol": order.symbol, "side": order.side,
            "quantity": order.quantity, "created_ts": order.created_ts,
            "status": order.status.value, "filled_quantity": order.filled_quantity,
            "last_event_ts": order.last_event_ts, "fill_ids": order.fill_ids,
        }, allow_nan=False)

    def create_order(self, order: Order) -> None:
        import math
        if not order.order_id.strip() or not order.symbol.strip() or order.side not in ("buy", "sell"):
            raise ValueError("paper order identity and side are invalid")
        if not math.isfinite(order.quantity) or order.quantity <= 0 or order.created_ts < 0:
            raise ValueError("paper order quantity and timestamp are invalid")
        if order.status is not OrderStatus.PENDING or order.filled_quantity != 0 or order.fill_ids:
            raise ValueError("new paper orders must start pending and unfilled")
        with self._connect() as db:
            db.execute("INSERT INTO paper_orders VALUES(?,?)", (order.order_id, self._encode_order(order)))

    def get_order(self, order_id: str) -> Order | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM paper_orders WHERE order_id=?", (order_id,)).fetchone()
        if row is None:
            return None
        data = json.loads(row[0])
        data["status"] = OrderStatus(data["status"])
        data["fill_ids"] = tuple(data["fill_ids"])
        return Order(**data)

    def apply_fill(self, fill: Fill, accounting_fill: AccountingFill | None = None) -> Order:
        """Compatibility entry point; accounting is mandatory and cannot be bypassed."""
        if accounting_fill is None:
            raise ValueError("accounting_fill is required; use atomic order/accounting recording")
        order, _ = self.apply_fill_and_accounting(fill, accounting_fill)
        return order

    @staticmethod
    def _encode_accounting_state(state: AccountingState) -> str:
        return json.dumps({
            "cash_base": state.cash_base,
            "realized_pnl_base": state.realized_pnl_base,
            "fees_paid_base": state.fees_paid_base,
            "positions": [{"symbol": p.symbol, "quantity": p.quantity,
                           "average_cost_base": p.average_cost_base} for p in state.positions],
            "applied_fills": [{
                "fill_id": f.fill_id, "symbol": f.symbol, "side": f.side,
                "quantity": f.quantity, "price": f.price, "fee": f.fee,
                "currency": f.currency, "contract_multiplier": f.contract_multiplier,
                "fx_to_base": f.fx_to_base, "timestamp": f.timestamp,
            } for f in state.applied_fills],
            "last_timestamp": state.last_timestamp,
        }, sort_keys=True, allow_nan=False)

    @staticmethod
    def _decode_accounting_state(payload: str) -> AccountingState:
        from .accounting import Position
        data = json.loads(payload)
        data["positions"] = tuple(Position(**item) for item in data["positions"])
        data["applied_fills"] = tuple(AccountingFill(**item) for item in data["applied_fills"])
        return AccountingState(**data)

    @staticmethod
    def _chain_digest(sequence: int, previous_hash: str, event_hash: str) -> str:
        canonical = json.dumps(
            {"sequence": sequence, "previous_hash": previous_hash, "event_hash": event_hash},
            sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def _migrate_audit_chain(cls, db: sqlite3.Connection) -> None:
        columns = {row[1] for row in db.execute("PRAGMA table_info(paper_accounting_audit)")}
        legacy_schema = "previous_hash" not in columns and "chain_hash" not in columns
        if ("previous_hash" in columns) != ("chain_hash" in columns):
            raise RuntimeError("partial accounting audit-chain schema; manual reconciliation required")
        if legacy_schema:
            db.execute("ALTER TABLE paper_accounting_audit ADD COLUMN previous_hash TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE paper_accounting_audit ADD COLUMN chain_hash TEXT NOT NULL DEFAULT ''")
        previous = ""
        rows = db.execute(
            "SELECT sequence,event_hash,payload,previous_hash,chain_hash "
            "FROM paper_accounting_audit ORDER BY sequence"
        ).fetchall()
        for sequence, event_hash, payload, previous_hash, chain_hash in rows:
            expected_event = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            if event_hash != expected_event:
                raise RuntimeError("legacy accounting audit event hash mismatch; manual reconciliation required")
            expected_chain = cls._chain_digest(sequence, previous, event_hash)
            if legacy_schema:
                db.execute(
                    "UPDATE paper_accounting_audit SET previous_hash=?,chain_hash=? WHERE sequence=?",
                    (previous, expected_chain, sequence),
                )
            elif previous_hash != previous or chain_hash != expected_chain:
                raise RuntimeError("accounting audit chain mismatch; manual reconciliation required")
            previous = expected_chain

    @staticmethod
    def _audit_chain_valid(db: sqlite3.Connection, *, allow_unaccounted: bool = False) -> bool:
        rows = db.execute(
            "SELECT sequence,fill_id,event_hash,payload,previous_hash,chain_hash "
            "FROM paper_accounting_audit ORDER BY sequence"
        ).fetchall()
        accounting = {
            row[0]: row[1] for row in db.execute(
                "SELECT fill_id,payload FROM paper_accounting_fills"
            ).fetchall()
        }
        previous = ""
        seen: set[str] = set()
        for sequence, fill_id, event_hash, payload, previous_hash, chain_hash in rows:
            if fill_id in seen or previous_hash != previous:
                return False
            if hashlib.sha256(payload.encode("utf-8")).hexdigest() != event_hash:
                return False
            if chain_hash != SQLitePaperLedger._chain_digest(sequence, previous, event_hash):
                return False
            try:
                event = json.loads(payload)
                fill_payload = (
                    event.get("accounting_fill")
                    if event.get("event_type") == "legacy_fill_reconciliation"
                    else event
                )
                canonical = json.dumps(fill_payload, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError):
                return False
            if accounting.get(fill_id) != canonical:
                return False
            seen.add(fill_id)
            previous = chain_hash
        unaccounted = db.execute(
            """SELECT COUNT(*) FROM paper_fills f
               LEFT JOIN paper_accounting_fills a ON a.fill_id=f.fill_id
               WHERE a.fill_id IS NULL"""
        ).fetchone()[0]
        return (allow_unaccounted or not unaccounted) and len(rows) == len(accounting) and seen == set(accounting)

    def legacy_unaccounted_fill_count(self) -> int:
        with self._connect() as db:
            return db.execute(
                """SELECT COUNT(*) FROM paper_fills f
                   LEFT JOIN paper_accounting_fills a ON a.fill_id=f.fill_id
                   WHERE a.fill_id IS NULL"""
            ).fetchone()[0]

    def record_legacy_fill_accounting(
        self, fill: Fill, accounting_fill: AccountingFill, *,
        reviewed_by: str, reason: str,
    ) -> AccountingState:
        """Reconcile a historical order fill only with exact, reviewer-attributed evidence."""
        if not isinstance(reviewed_by, str) or not reviewed_by.strip():
            raise ValueError("reviewed_by is required")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason is required")
        validate_accounting_fill(accounting_fill)
        if (
            fill.fill_id != accounting_fill.fill_id
            or fill.symbol != accounting_fill.symbol
            or fill.side != accounting_fill.side
            or fill.quantity != accounting_fill.quantity
            or fill.price != accounting_fill.price
            or fill.timestamp != accounting_fill.timestamp
        ):
            raise ValueError("order fill and accounting fill do not describe the same event")
        order_payload = json.dumps({
            "order_id": fill.order_id, "symbol": fill.symbol, "side": fill.side,
            "quantity": fill.quantity, "price": fill.price, "timestamp": fill.timestamp,
        }, allow_nan=False, sort_keys=True)
        accounting_payload = json.dumps({
            "fill_id": accounting_fill.fill_id, "symbol": accounting_fill.symbol,
            "side": accounting_fill.side, "quantity": accounting_fill.quantity,
            "price": accounting_fill.price, "fee": accounting_fill.fee,
            "currency": accounting_fill.currency,
            "contract_multiplier": accounting_fill.contract_multiplier,
            "fx_to_base": accounting_fill.fx_to_base, "timestamp": accounting_fill.timestamp,
        }, allow_nan=False, sort_keys=True)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            if not self._audit_chain_valid(db, allow_unaccounted=True):
                raise RuntimeError("paper accounting audit chain is invalid; reconciliation halted")
            legacy = db.execute(
                "SELECT order_id,payload FROM paper_fills WHERE fill_id=?", (fill.fill_id,)
            ).fetchone()
            if legacy != (fill.order_id, order_payload):
                raise ValueError("legacy order fill does not exactly match reviewed evidence")
            if db.execute(
                "SELECT 1 FROM paper_accounting_fills WHERE fill_id=?", (fill.fill_id,)
            ).fetchone():
                raise ValueError("legacy fill already has accounting evidence")
            state_row = db.execute(
                "SELECT payload FROM paper_accounting_state WHERE singleton=1"
            ).fetchone()
            if state_row is None:
                raise RuntimeError("paper accounting state is missing")
            updated = apply_accounting_fill(
                self._decode_accounting_state(state_row[0]), accounting_fill
            )
            audit_payload = json.dumps({
                "event_type": "legacy_fill_reconciliation",
                "reviewed_by": reviewed_by.strip(),
                "reason": reason.strip(),
                "accounting_fill": json.loads(accounting_payload),
            }, sort_keys=True, allow_nan=False)
            db.execute(
                "INSERT INTO paper_accounting_fills(fill_id,payload) VALUES(?,?)",
                (fill.fill_id, accounting_payload),
            )
            db.execute(
                "UPDATE paper_accounting_state SET payload=? WHERE singleton=1",
                (self._encode_accounting_state(updated),),
            )
            previous_row = db.execute(
                "SELECT chain_hash FROM paper_accounting_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous = previous_row[0] if previous_row else ""
            event_hash = hashlib.sha256(audit_payload.encode("utf-8")).hexdigest()
            sequence = db.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM paper_accounting_audit"
            ).fetchone()[0]
            chain_hash = self._chain_digest(sequence, previous, event_hash)
            db.execute(
                """INSERT INTO paper_accounting_audit
                   (sequence,fill_id,event_hash,payload,previous_hash,chain_hash)
                   VALUES(?,?,?,?,?,?)""",
                (sequence, fill.fill_id, event_hash, audit_payload, previous, chain_hash),
            )
            db.execute("COMMIT")
            return updated
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def verify_audit_chain(self) -> bool:
        with self._connect() as db:
            return self._audit_chain_valid(db)

    def backup_to(self, destination: str | Path) -> str:
        """Create a consistent SQLite backup and verify restored ledger evidence."""
        import os
        target_path = Path(destination)
        if target_path.resolve() == Path(self.path).resolve():
            raise ValueError("backup destination must differ from the live ledger")
        if target_path.exists():
            raise FileExistsError("backup destination already exists; refusing to overwrite")
        if not target_path.parent.exists():
            raise FileNotFoundError("backup destination directory does not exist")
        if not self.verify_audit_chain():
            raise RuntimeError("cannot back up a ledger with invalid audit evidence")
        source = self._connect()
        target = sqlite3.connect(str(target_path))
        try:
            source.backup(target)
            integrity = target.execute("PRAGMA integrity_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise RuntimeError("SQLite backup integrity check failed")
            target.commit()
        except Exception:
            target.close()
            source.close()
            target_path.unlink(missing_ok=True)
            raise
        else:
            target.close()
            source.close()
        try:
            os.chmod(target_path, 0o600)
        except OSError:
            target_path.unlink(missing_ok=True)
            raise
        restored = SQLitePaperLedger(target_path, initial_cash_base=0)
        with restored._connect() as db:
            integrity = db.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or integrity[0] != "ok" or not restored.verify_audit_chain():
            target_path.unlink(missing_ok=True)
            raise RuntimeError("restored backup failed integrity or audit verification")
        return str(target_path)

    def accounting_state(self) -> AccountingState:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload FROM paper_accounting_state WHERE singleton=1"
            ).fetchone()
        if row is None:
            raise RuntimeError("paper accounting state is missing")
        return self._decode_accounting_state(row[0])

    def apply_fill_and_accounting(
        self, fill: Fill, accounting_fill: AccountingFill
    ) -> tuple[Order, AccountingState]:
        """Atomically persist order fill, accounting state and chained audit evidence."""
        validate_accounting_fill(accounting_fill)
        if (
            fill.fill_id != accounting_fill.fill_id
            or fill.symbol != accounting_fill.symbol
            or fill.side != accounting_fill.side
            or fill.quantity != accounting_fill.quantity
            or fill.price != accounting_fill.price
            or fill.timestamp != accounting_fill.timestamp
        ):
            raise ValueError("order fill and accounting fill do not describe the same event")

        order_payload = json.dumps({
            "order_id": fill.order_id, "symbol": fill.symbol, "side": fill.side,
            "quantity": fill.quantity, "price": fill.price, "timestamp": fill.timestamp,
        }, allow_nan=False, sort_keys=True)
        accounting_payload = json.dumps({
            "fill_id": accounting_fill.fill_id, "symbol": accounting_fill.symbol,
            "side": accounting_fill.side, "quantity": accounting_fill.quantity,
            "price": accounting_fill.price, "fee": accounting_fill.fee,
            "currency": accounting_fill.currency,
            "contract_multiplier": accounting_fill.contract_multiplier,
            "fx_to_base": accounting_fill.fx_to_base, "timestamp": accounting_fill.timestamp,
        }, allow_nan=False, sort_keys=True)

        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM paper_orders WHERE order_id=?", (fill.order_id,)
            ).fetchone()
            if row is None:
                raise ValueError("unknown paper order")
            data = json.loads(row[0])
            data["status"] = OrderStatus(data["status"])
            data["fill_ids"] = tuple(data["fill_ids"])
            current = Order(**data)

            if not self._audit_chain_valid(db, allow_unaccounted=True):
                raise RuntimeError("paper accounting audit chain is invalid; execution halted")
            existing_order_fill = db.execute(
                "SELECT payload FROM paper_fills WHERE fill_id=?", (fill.fill_id,)
            ).fetchone()
            existing_accounting_fill = db.execute(
                "SELECT payload FROM paper_accounting_fills WHERE fill_id=?", (fill.fill_id,)
            ).fetchone()
            if existing_order_fill is not None or existing_accounting_fill is not None:
                if (
                    existing_order_fill is None or existing_accounting_fill is None
                    or existing_order_fill[0] != order_payload
                    or existing_accounting_fill[0] != accounting_payload
                ):
                    raise ValueError("inconsistent or conflicting duplicate paper fill")
                state_row = db.execute(
                    "SELECT payload FROM paper_accounting_state WHERE singleton=1"
                ).fetchone()
                if state_row is None:
                    raise RuntimeError("paper accounting state is missing")
                db.execute("COMMIT")
                return current, self._decode_accounting_state(state_row[0])

            legacy_count = db.execute(
                """SELECT COUNT(*) FROM paper_fills f
                   LEFT JOIN paper_accounting_fills a ON a.fill_id=f.fill_id
                   WHERE a.fill_id IS NULL"""
            ).fetchone()[0]
            if legacy_count:
                raise RuntimeError(
                    f"{legacy_count} legacy paper fills lack accounting evidence; "
                    "reconcile them explicitly before accepting new fills"
                )

            updated_order = apply_order_fill(current, fill)
            state_row = db.execute(
                "SELECT payload FROM paper_accounting_state WHERE singleton=1"
            ).fetchone()
            if state_row is None:
                raise RuntimeError("paper accounting state is missing")
            updated_state = apply_accounting_fill(
                self._decode_accounting_state(state_row[0]), accounting_fill
            )
            db.execute(
                "UPDATE paper_orders SET payload=? WHERE order_id=?",
                (self._encode_order(updated_order), fill.order_id),
            )
            db.execute(
                "INSERT INTO paper_fills(fill_id,order_id,payload) VALUES(?,?,?)",
                (fill.fill_id, fill.order_id, order_payload),
            )
            db.execute(
                "INSERT INTO paper_accounting_fills(fill_id,payload) VALUES(?,?)",
                (fill.fill_id, accounting_payload),
            )
            db.execute(
                "UPDATE paper_accounting_state SET payload=? WHERE singleton=1",
                (self._encode_accounting_state(updated_state),),
            )
            previous_row = db.execute(
                "SELECT chain_hash FROM paper_accounting_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous_hash = previous_row[0] if previous_row else ""
            event_hash = hashlib.sha256(accounting_payload.encode("utf-8")).hexdigest()
            sequence_row = db.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM paper_accounting_audit"
            ).fetchone()
            sequence = sequence_row[0]
            chain_hash = self._chain_digest(sequence, previous_hash, event_hash)
            db.execute(
                "INSERT INTO paper_accounting_audit"
                "(sequence,fill_id,event_hash,payload,previous_hash,chain_hash) "
                "VALUES(?,?,?,?,?,?)",
                (sequence, fill.fill_id, event_hash, accounting_payload, previous_hash, chain_hash),
            )
            db.execute("COMMIT")
            return updated_order, updated_state
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def accounting_fill_count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM paper_accounting_fills").fetchone()[0]

    def accounting_audit_count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM paper_accounting_audit").fetchone()[0]

    def fill_count(self, order_id: str) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM paper_fills WHERE order_id=?", (order_id,)).fetchone()[0]
