from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_systemd_worker_unit_uses_dedicated_identity_and_hardening():
    unit = (ROOT / "ops/systemd/nexora-outbox-worker.service").read_text(encoding="utf-8")
    required = (
        "User=nexora-worker",
        "Group=nexora-worker",
        "LoadCredential=worker-dsn:/etc/nexora/worker-dsn",
        "Environment=NEXORA_WORKER_DSN_FILE=%d/worker-dsn",
        "ExecStart=/opt/nexora/venv/bin/nexora-worker",
        "Restart=on-failure",
        "RestartSec=5",
        "KillSignal=SIGTERM",
        "TimeoutStopSec=30",
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "ProtectSystem=strict",
        "ProtectHome=true",
        "UMask=0077",
    )
    for setting in required:
        assert setting in unit


def test_worker_environment_example_contains_no_database_secret():
    env = (ROOT / "ops/systemd/worker.env.example").read_text(encoding="utf-8")
    assert "NEXORA_WORKER_DSN=" not in env
    assert "NEXORA_WORKER_DSN_FILE=" not in env
    assert "NEXORA_WORKER_HANDLER_FACTORY=nexora." in env
    assert "NEXORA_WORKER_TENANT_ID=" in env


def test_worker_role_provisioning_never_creates_login_or_superuser():
    sql = (ROOT / "ops/staging/free/worker-roles.sql").read_text(encoding="utf-8")
    assert "NOLOGIN" in sql
    assert "NOSUPERUSER" in sql
    assert "NOBYPASSRLS" in sql
    assert "NOINHERIT" in sql
    assert "CREATE ROLE nexora_runtime" in sql
    assert "CREATE ROLE nexora_operations_runtime" in sql
    assert "PASSWORD '" not in sql.upper()
    assert "PASSWORD=" not in sql.upper()
