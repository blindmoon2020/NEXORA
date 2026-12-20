from types import ModuleType
import sys

import pytest

from nexora.runtime.worker_cli import (
    build_worker_from_environment,
    load_handler_factory,
)


def handlers():
    return {"paper.fill.recorded": lambda connection, payload: None}


def base_env():
    return {
        "NEXORA_WORKER_DSN": "postgresql://worker@db.example/nexora?sslmode=verify-full&sslrootcert=/run/secrets/postgres-ca.pem",
        "NEXORA_WORKER_TENANT_ID": "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA",
        "NEXORA_WORKER_ID": "worker-a",
        "NEXORA_WORKER_CONSUMER_NAME": "paper-fill-consumer",
        "NEXORA_WORKER_HANDLER_FACTORY": "nexora.handlers.test_handlers:build_handlers",
"NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX": "33" * 32,
        "NEXORA_TENANT_CONTEXT_KEY_ID": "stage7-test-v1",
        "NEXORA_TENANT_CONTEXT_SUBJECT_ID": "worker-a",
        "NEXORA_TENANT_CONTEXT_SCOPES": "outbox:worker",
    }


def test_handler_factory_only_imports_valid_nexora_module(monkeypatch):
    package = ModuleType("nexora.handlers")
    package.__path__ = []
    module = ModuleType("nexora.handlers.test_handlers")
    module.build_handlers = handlers
    monkeypatch.setitem(sys.modules, "nexora.handlers", package)
    monkeypatch.setitem(sys.modules, "nexora.handlers.test_handlers", module)

    factory = load_handler_factory("nexora.handlers.test_handlers:build_handlers")
    loaded = factory()
    assert set(loaded) == {"paper.fill.recorded"}
    assert callable(loaded["paper.fill.recorded"])

    with pytest.raises(ValueError, match="nexora"):
        load_handler_factory("external_package.handlers:build_handlers")
    with pytest.raises(ValueError, match="package.module:factory"):
        load_handler_factory("nexora.handlers.test_handlers")



def test_worker_rejects_missing_or_overprivileged_tenant_context():
    from nexora.runtime.worker_cli import build_worker_from_environment

    invalid = [
        ("NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX", "", "exactly one"),
        ("NEXORA_TENANT_CONTEXT_KEY_ID", "", "NEXORA_TENANT_CONTEXT_KEY_ID"),
        ("NEXORA_TENANT_CONTEXT_SUBJECT_ID", "different-worker", "must match"),
        ("NEXORA_TENANT_CONTEXT_SCOPES", "outbox:worker,portfolio:write", "only outbox:worker"),
        ("NEXORA_TENANT_CONTEXT_SCOPES", "", "only outbox:worker"),
    ]
    for key, value, message in invalid:
        env = base_env()
        if key == "NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX" and value == "":
            env.pop(key)
        else:
            env[key] = value
        with pytest.raises(ValueError, match=message):
            build_worker_from_environment(
                env, connect_factory=lambda: None, handlers=handlers()
            )


def test_worker_rejects_short_or_malformed_tenant_context_key():
    env = base_env()
    env["NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX"] = "abcd"
    with pytest.raises(ValueError, match="at least 32 bytes"):
        build_worker_from_environment(env, connect_factory=lambda: None, handlers=handlers())

    env = base_env()
    env["NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX"] = "not-hex"
    with pytest.raises(ValueError, match="unavailable or malformed"):
        build_worker_from_environment(env, connect_factory=lambda: None, handlers=handlers())


def test_worker_accepts_exact_worker_identity_and_minimum_scope():
    worker, tenant_id, _ = build_worker_from_environment(
        base_env(), connect_factory=lambda: None, handlers=handlers()
    )
    assert worker.worker_id == "worker-a"
    assert tenant_id == "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def test_build_worker_requires_explicit_tenant_and_handler_factory():
    env = base_env()
    env.pop("NEXORA_WORKER_TENANT_ID")
    with pytest.raises(ValueError, match="NEXORA_WORKER_TENANT_ID"):
        build_worker_from_environment(env, connect_factory=lambda: None, handlers=handlers())

    env = base_env()
    env["NEXORA_WORKER_TENANT_ID"] = "not-a-uuid"
    with pytest.raises(ValueError, match="must be a UUID"):
        build_worker_from_environment(env, connect_factory=lambda: None, handlers=handlers())

    env = base_env()
    env.pop("NEXORA_WORKER_HANDLER_FACTORY")
    with pytest.raises(ValueError, match="NEXORA_WORKER_HANDLER_FACTORY"):
        build_worker_from_environment(env, connect_factory=lambda: None)


def test_build_worker_normalizes_tenant_and_applies_bounded_settings():
    env = base_env()
    env.update({
        "NEXORA_WORKER_BATCH_LIMIT": "25",
        "NEXORA_WORKER_MAX_ATTEMPTS": "6",
        "NEXORA_WORKER_RETRY_DELAY_SECONDS": "2",
        "NEXORA_WORKER_MAX_RETRY_DELAY_SECONDS": "16",
        "NEXORA_WORKER_BASE_BACKOFF_SECONDS": "0.5",
        "NEXORA_WORKER_MAX_BACKOFF_SECONDS": "8",
        "NEXORA_WORKER_MAX_CONSECUTIVE_FAILURES": "4",
    })
    worker, tenant_id, settings = build_worker_from_environment(
        env, connect_factory=lambda: None, handlers=handlers()
    )

    assert tenant_id == "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    assert worker.worker_id == "worker-a"
    assert worker.max_attempts == 6
    assert worker.retry_delay_seconds == 2
    assert worker.max_retry_delay_seconds == 16
    assert settings == {
        "poll_interval_seconds": 1.0,
        "batch_limit": 25,
        "base_backoff_seconds": 0.5,
        "max_backoff_seconds": 8.0,
        "max_consecutive_failures": 4,
    }


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("NEXORA_WORKER_DB_ROLE", "postgres", "must be nexora_runtime"),
        ("NEXORA_WORKER_BATCH_LIMIT", "501", "between 1 and 500"),
        ("NEXORA_WORKER_MAX_ATTEMPTS", "1001", "between 1 and 1000"),
        ("NEXORA_WORKER_MAX_BACKOFF_SECONDS", "nan", "finite and between"),
        ("NEXORA_WORKER_MAX_RETRY_DELAY_SECONDS", "1", "between retry_delay_seconds"),
    ],
)
def test_build_worker_rejects_unsafe_or_inconsistent_environment(key, value, message):
    env = base_env()
    env[key] = value
    with pytest.raises(ValueError, match=message):
        build_worker_from_environment(
            env, connect_factory=lambda: None, handlers=handlers()
        )


def test_build_worker_fails_closed_when_handler_factory_returns_no_handlers():
    with pytest.raises(ValueError, match="non-empty topic mapping"):
        build_worker_from_environment(
            base_env(), connect_factory=lambda: None, handlers={}
        )


def test_worker_reads_database_dsn_from_protected_credential_file(tmp_path):
    dsn_file = tmp_path / "worker-dsn"
    dsn_file.write_text("postgresql://worker@db.example/nexora?sslmode=verify-full&sslrootcert=/run/secrets/postgres-ca.pem", encoding="utf-8")
    env = base_env()
    env.pop("NEXORA_WORKER_DSN")
    env["NEXORA_WORKER_DSN_FILE"] = str(dsn_file)

    worker, tenant_id, _ = build_worker_from_environment(
        env, connect_factory=lambda: None, handlers=handlers()
    )
    assert worker.worker_id == "worker-a"
    assert tenant_id == "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

    env["NEXORA_WORKER_DSN"] = "postgresql://another"
    with pytest.raises(ValueError, match="exactly one"):
        build_worker_from_environment(env, connect_factory=lambda: None, handlers=handlers())


def test_worker_cli_starts_supervised_process_and_emits_lifecycle_callbacks(monkeypatch):
    from nexora.runtime import worker_cli

    class FakeWorker:
        worker_id = "worker-a"
        consumer_name = "paper-fill-consumer"

        def serve(self, **kwargs):
            kwargs["on_retry"](1, 0.5, "OSError")
            kwargs["on_recovered"](1)
            kwargs["on_batch_result"](
                type("Batch", (), {
                    "claimed": 1, "delivered": 1, "retried": 0,
                    "dead_lettered": 0, "failure_types": (),
                })()
            )

    monkeypatch.setattr(
        worker_cli, "build_worker_from_environment",
        lambda: (FakeWorker(), "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", {
            "poll_interval_seconds": 1.0, "batch_limit": 10,
            "base_backoff_seconds": 1.0, "max_backoff_seconds": 30.0,
            "max_consecutive_failures": 5,
        }),
    )
    monkeypatch.setattr(worker_cli.signal, "signal", lambda *args: None)

    assert worker_cli.main() == 0


def test_worker_cli_does_not_log_configuration_exception_messages(monkeypatch, caplog):
    import logging
    from nexora.runtime import worker_cli

    caplog.set_level(logging.INFO, logger="nexora.worker")
    monkeypatch.setattr(
        worker_cli, "build_worker_from_environment",
        lambda: (_ for _ in ()).throw(ValueError("postgresql://private-password")),
    )

    assert worker_cli.main() == 2
    assert "private-password" not in caplog.text
    assert "ValueError" in caplog.text


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://worker:secret@db.example/nexora",
        "postgresql://worker:secret@db.example/nexora?sslmode=prefer&sslrootcert=/ca.pem",
        "postgresql://worker:secret@db.example/nexora?sslmode=verify-full",
        "postgresql://worker:secret@db.example/nexora?sslmode=require&sslrootcert=/ca.pem",
    ],
)
def test_worker_rejects_database_dsn_without_verified_tls_and_explicit_ca(dsn):
    from nexora.runtime.worker_cli import _validate_secure_dsn

    with pytest.raises(ValueError):
        _validate_secure_dsn(dsn)


def test_worker_accepts_only_verify_full_with_explicit_ca():
    from nexora.runtime.worker_cli import _validate_secure_dsn

    _validate_secure_dsn(
        "postgresql://worker:secret@db.example/nexora"
        "?sslmode=verify-full&sslrootcert=/run/secrets/postgres-ca.pem"
    )
