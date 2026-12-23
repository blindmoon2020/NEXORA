from __future__ import annotations

import json

from nexora.api.app import NexoraAPI
from nexora.security.identity import AuthenticationBoundary


class _UnusedVerifier:
    def verify(self, token, *, issuer, audience, now_ts):
        raise AssertionError("unknown execution routes must not authenticate or dispatch")


class _UnusedMemberships:
    def get_membership(self, *, subject, tenant_id):
        raise AssertionError("unknown execution routes must not resolve memberships")


class _NeverRevoked:
    def register_session_and_check(self, *, issuer, token_id, subject, tenant_id, expires_at):
        raise AssertionError("unknown execution routes must not check revocations")


def _app():
    auth = AuthenticationBoundary(
        verifier=_UnusedVerifier(),
        memberships=_UnusedMemberships(),
        issuer="https://issuer.invalid",
        audience="nexora-test",
        revocations=_NeverRevoked(),
    )
    return NexoraAPI(auth, clock=lambda: 1)


def _request(app, method: str, path: str):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = headers

    body = b"".join(app({
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": "0",
        "wsgi.input": __import__("io").BytesIO(b""),
        "SERVER_NAME": "localhost",
        "SERVER_PORT": "80",
        "wsgi.url_scheme": "http",
    }, start_response))
    return captured, json.loads(body)


def test_wsgi_exposes_no_order_or_execution_route():
    app = _app()
    for path in (
        "/v1/orders",
        "/v1/paper-orders",
        "/v1/execution/orders",
        "/v1/trading/orders",
    ):
        response, payload = _request(app, "GET", path)
        assert response["status"] == "404 Not Found"
        assert payload == {"error": "not_found"}


def test_wsgi_rejects_order_submission_methods_globally():
    app = _app()
    for path in ("/v1/orders", "/v1/paper-orders", "/v1/execution/orders"):
        response, payload = _request(app, "POST", path)
        assert response["status"] == "405 Method Not Allowed"
        assert payload == {"error": "method_not_allowed"}


def test_health_endpoint_explicitly_reports_live_execution_disabled():
    response, payload = _request(_app(), "GET", "/health")
    assert response["status"] == "200 OK"
    assert payload["live_execution"] is False


def test_postgres_workflow_rejects_sqlite_ledger_as_order_store(tmp_path):
    import pytest

    from nexora.execution.sqlite_ledger import SQLitePaperLedger
    from nexora.execution.workflow import PostgresPaperExecutionWorkflow
    from nexora.risk import RiskGate, RiskLimits

    class _Verifier:
        def verify(self, evidence):
            return False

    with pytest.raises(TypeError, match="PostgresPaperOrderStore is required"):
        PostgresPaperExecutionWorkflow(
            RiskGate(RiskLimits()),
            order_store=SQLitePaperLedger(tmp_path / "not-postgres.db"),
            approval_store=object(),
            approval_verifier=_Verifier(),
            kill_switch=object(),
        )


def _postgres_workflow_parts(database):
    from nexora.execution.postgres_approval import PostgresApprovalStore
    from nexora.execution.postgres_store import PostgresPaperOrderStore
    from nexora.operations.postgres import PostgresOperationsStore

    order_store = object.__new__(PostgresPaperOrderStore)
    approval_store = object.__new__(PostgresApprovalStore)
    kill_switch = object.__new__(PostgresOperationsStore)
    order_store._database = database
    approval_store._database = database
    kill_switch._database = database
    return order_store, approval_store, kill_switch


def test_postgres_workflow_accepts_only_one_shared_database_identity():
    from nexora.execution.workflow import PostgresPaperExecutionWorkflow

    class _Verifier:
        def verify(self, evidence):
            return False

    database = object()
    order_store, approval_store, kill_switch = _postgres_workflow_parts(database)
    workflow = PostgresPaperExecutionWorkflow(
        object(),
        order_store=order_store,
        approval_store=approval_store,
        approval_verifier=_Verifier(),
        kill_switch=kill_switch,
    )
    assert workflow.order_store is order_store
    assert workflow.approval_store is approval_store
    assert workflow.kill_switch is kill_switch


def test_postgres_workflow_rejects_mixed_database_objects():
    import pytest

    from nexora.execution.workflow import PostgresPaperExecutionWorkflow

    class _Verifier:
        def verify(self, evidence):
            return False

    order_store, approval_store, kill_switch = _postgres_workflow_parts(object())
    approval_store._database = object()
    with pytest.raises(ValueError, match="must share one PostgreSQL tenant database"):
        PostgresPaperExecutionWorkflow(
            object(),
            order_store=order_store,
            approval_store=approval_store,
            approval_verifier=_Verifier(),
            kill_switch=kill_switch,
        )


def test_postgres_workflow_rejects_non_postgres_approval_store(tmp_path):
    import pytest

    from nexora.execution.sqlite_ledger import SQLitePaperLedger
    from nexora.execution.workflow import PostgresPaperExecutionWorkflow

    class _Verifier:
        def verify(self, evidence):
            return False

    order_store, _, kill_switch = _postgres_workflow_parts(object())
    with pytest.raises(TypeError, match="PostgresApprovalStore is required"):
        PostgresPaperExecutionWorkflow(
            object(),
            order_store=order_store,
            approval_store=SQLitePaperLedger(tmp_path / "approval-is-not-a-store.db"),
            approval_verifier=_Verifier(),
            kill_switch=kill_switch,
        )


def test_postgres_workflow_rejects_non_postgres_kill_switch():
    import pytest

    from nexora.execution.workflow import PostgresPaperExecutionWorkflow

    class _Verifier:
        def verify(self, evidence):
            return False

    order_store, approval_store, _ = _postgres_workflow_parts(object())
    with pytest.raises(TypeError, match="PostgresOperationsStore is required"):
        PostgresPaperExecutionWorkflow(
            object(),
            order_store=order_store,
            approval_store=approval_store,
            approval_verifier=_Verifier(),
            kill_switch=object(),
        )
