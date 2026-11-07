"""Unit/contract tests run against an isolated database (SQLite by default).

They never touch the database named by IOPS_DATABASE_URL; set IOPS_TEST_DATABASE_URL
to run them against a disposable PostgreSQL database instead.
"""

import os
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="iops-tests-")
os.environ["IOPS_DATABASE_URL"] = os.environ.get("IOPS_TEST_DATABASE_URL") or (
    f"sqlite:///{_TMP}/test.db"
)
os.environ["IOPS_FAULTS_ENABLED"] = "false"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import delete  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def migrated() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


@pytest.fixture
def db(migrated):
    from app.database import SessionLocal
    from app.models import Job, JobEvent, Prediction

    session = SessionLocal()
    yield session
    session.close()
    with SessionLocal() as cleanup:
        for model in (JobEvent, Prediction, Job):
            cleanup.execute(delete(model))
        cleanup.commit()


@pytest.fixture
def enqueued(monkeypatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.routes.enqueue_inference",
        lambda job_id, request_id: calls.append((str(job_id), request_id)),
    )
    return calls


@pytest.fixture
def client(db, enqueued):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
