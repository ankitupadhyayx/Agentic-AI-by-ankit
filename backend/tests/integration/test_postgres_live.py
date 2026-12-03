"""Optional live PostgreSQL integration tests (skipped unless RUN_LIVE_POSTGRES_TESTS=1)."""

import os
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest

from app.core.config import Settings
from app.persistence.database import DatabaseManager
from app.persistence.event_service import ExecutionEventService
from app.persistence.idempotency import IdempotencyService, compute_request_hash
from app.persistence.repositories import ResearchRepository

_LIVE_PG_URL = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL") or ""
_RUN_LIVE = os.getenv("RUN_LIVE_POSTGRES_TESTS", "").strip() in {"1", "true", "TRUE"}

pytestmark = pytest.mark.skipif(
    not (_RUN_LIVE and _LIVE_PG_URL.startswith("postgresql")),
    reason="Set RUN_LIVE_POSTGRES_TESTS=1 and TEST_DATABASE_URL=postgresql+psycopg://... to run.",
)


def test_postgres_live_migrations_pooling_and_idempotency() -> None:
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", _LIVE_PG_URL)
    command.upgrade(alembic_cfg, "head")

    settings = Settings(_env_file=None, DATABASE_URL=_LIVE_PG_URL)
    db = DatabaseManager(
        _LIVE_PG_URL,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT_SECONDS,
        pool_recycle=settings.DB_POOL_RECYCLE_SECONDS,
        connect_timeout=settings.DB_CONNECT_TIMEOUT_SECONDS,
        statement_timeout_ms=settings.DB_STATEMENT_TIMEOUT_MS,
    )
    try:
        assert db.check_health() is True
        assert db.backend_name == "postgresql"

        repo = ResearchRepository(db, ExecutionEventService(db))
        idem = IdempotencyService(db, ttl_seconds=600)
        scope = f"pg-live-{uuid4().hex}"
        req_hash = compute_request_hash({"message": "PG live verification"})
        res = idem.begin(
            scope_key=scope,
            operation="research_create",
            idempotency_key="live-key-1",
            request_hash=req_hash,
        )
        assert res.mode == "NEW" and res.record_id is not None
        idem.complete(
            res.record_id,
            status_code=202,
            response_body={"execution_id": str(uuid4())},
            resource_id="pg-test",
        )
        replay = idem.begin(
            scope_key=scope,
            operation="research_create",
            idempotency_key="live-key-1",
            request_hash=req_hash,
        )
        assert replay.mode == "REPLAY"

        _sess, execution = repo.create_session_and_execution(
            original_objective="PG recovery verification",
            normalized_objective="PG recovery verification",
        )
        assert repo.claim_execution_lease(
            execution.id, worker_id="pg-worker", lease_seconds=30
        )
    finally:
        db.dispose()
