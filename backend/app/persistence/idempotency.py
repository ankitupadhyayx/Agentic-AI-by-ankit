"""Database-backed idempotency ledger and conflict detection service."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AppError
from app.persistence.database import DatabaseManager
from app.persistence.models import IdempotencyRecord


_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:/-]{1,128}$")


class InvalidIdempotencyKeyError(AppError):
    """Raised when an Idempotency-Key header contains invalid characters or length."""

    def __init__(self) -> None:
        super().__init__(
            code="INVALID_IDEMPOTENCY_KEY",
            message=(
                "Idempotency-Key must be 1-128 characters containing only letters, "
                "digits, and . _ : / -."
            ),
            status_code=400,
            details={"header": "Idempotency-Key"},
        )


class IdempotencyConflictError(AppError):
    """Raised when an Idempotency-Key is reused with a different request payload."""

    def __init__(self) -> None:
        super().__init__(
            code="IDEMPOTENCY_KEY_CONFLICT",
            message="The provided Idempotency-Key was already used for a different request payload.",
            status_code=409,
        )


class IdempotencyInProgressError(AppError):
    """Raised when another identical idempotent request is currently executing."""

    def __init__(self) -> None:
        super().__init__(
            code="IDEMPOTENCY_IN_PROGRESS",
            message="A request with this Idempotency-Key is already in progress. Retry shortly.",
            status_code=409,
            headers={"Retry-After": "1"},
        )


@dataclass(frozen=True, slots=True)
class IdempotencyBeginResult:
    """Outcome of starting or replaying an idempotent operation."""

    mode: str  # "NEW" or "REPLAY"
    record_id: UUID | None = None
    status_code: int | None = None
    response_body: dict[str, Any] | None = None
    resource_id: str | None = None


def validate_idempotency_key(raw_key: str) -> str:
    """Validate optional Idempotency-Key header syntax and length."""
    cleaned = raw_key.strip()
    if not cleaned or not _IDEMPOTENCY_KEY_PATTERN.fullmatch(cleaned):
        raise InvalidIdempotencyKeyError()
    return cleaned


def compute_request_hash(payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 hash of a structured request payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def derive_scope_key(
    *,
    owner_token_hash: str | None = None,
    client_key: str = "anonymous",
) -> str:
    """Isolate idempotency keys per authenticated caller or client key without raw tokens."""
    basis = f"owner:{owner_token_hash}" if owner_token_hash else f"client:{client_key}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


class IdempotencyService:
    """Persists idempotency outcomes across retries, restarts, and concurrent duplicates."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        *,
        ttl_seconds: int = 86400,
        ttl_hours: int | None = None,
    ) -> None:
        self._db_manager = db_manager
        resolved_ttl = ttl_hours * 3600 if ttl_hours is not None else ttl_seconds
        self._ttl_seconds = max(60, resolved_ttl)

    def begin(
        self,
        *,
        scope_key: str,
        operation: str,
        idempotency_key: str,
        request_hash: str,
    ) -> IdempotencyBeginResult:
        """Start a new idempotent operation, replay completed response, or reject conflict/race."""
        validated_key = validate_idempotency_key(idempotency_key)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=self._ttl_seconds)

        for _attempt in range(2):
            try:
                with self._db_manager.session_scope() as session:
                    existing = (
                        session.execute(
                            select(IdempotencyRecord).where(
                                IdempotencyRecord.scope_key == scope_key,
                                IdempotencyRecord.operation == operation,
                                IdempotencyRecord.idempotency_key == validated_key,
                            )
                        )
                        .scalars()
                        .first()
                    )
                    if existing is not None:
                        if existing.expires_at <= now:
                            existing.request_hash = request_hash
                            existing.status = "IN_PROGRESS"
                            existing.response_status_code = None
                            existing.response_body_json = None
                            existing.resource_id = None
                            existing.expires_at = expires_at
                            existing.updated_at = now
                            session.flush()
                            return IdempotencyBeginResult(mode="NEW", record_id=existing.id)

                        if not hmac.compare_digest(existing.request_hash, request_hash):
                            raise IdempotencyConflictError()

                        if (
                            existing.status == "COMPLETED"
                            and existing.response_body_json is not None
                        ):
                            return IdempotencyBeginResult(
                                mode="REPLAY",
                                record_id=existing.id,
                                status_code=existing.response_status_code or 200,
                                response_body=dict(existing.response_body_json),
                                resource_id=existing.resource_id,
                            )

                        if existing.status == "IN_PROGRESS":
                            raise IdempotencyInProgressError()

                        # Reclaim aborted/failed placeholder cleanly
                        existing.status = "IN_PROGRESS"
                        existing.response_status_code = None
                        existing.response_body_json = None
                        existing.resource_id = None
                        existing.expires_at = expires_at
                        existing.updated_at = now
                        session.flush()
                        return IdempotencyBeginResult(mode="NEW", record_id=existing.id)

                    record = IdempotencyRecord(
                        scope_key=scope_key,
                        operation=operation,
                        idempotency_key=validated_key,
                        request_hash=request_hash,
                        status="IN_PROGRESS",
                        expires_at=expires_at,
                    )
                    session.add(record)
                    session.flush()
                    return IdempotencyBeginResult(mode="NEW", record_id=record.id)
            except IntegrityError:
                # Concurrent writer inserted the same (scope_key, operation, idempotency_key);
                # retry once to inspect the committed row cleanly.
                continue

        raise IdempotencyInProgressError()

    def complete(
        self,
        record_id: UUID,
        *,
        status_code: int,
        response_body: dict[str, Any],
        resource_id: str | None = None,
    ) -> None:
        """Persist the canonical response body for subsequent idempotent replays."""
        now = datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            record = session.get(IdempotencyRecord, record_id)
            if record is None:
                return
            record.status = "COMPLETED"
            record.response_status_code = status_code
            record.response_body_json = dict(response_body)
            record.resource_id = resource_id[:64] if resource_id else None
            record.updated_at = now
            session.flush()

    def release(self, record_id: UUID) -> None:
        """Delete an in-progress idempotency claim when an operation fails before completing."""
        with self._db_manager.session_scope() as session:
            session.execute(
                delete(IdempotencyRecord).where(
                    IdempotencyRecord.id == record_id,
                    IdempotencyRecord.status == "IN_PROGRESS",
                )
            )

    def purge_expired(self, *, now: datetime | None = None) -> int:
        """Delete expired idempotency ledger rows and return deleted row count."""
        cutoff = now or datetime.now(timezone.utc)
        with self._db_manager.session_scope() as session:
            result = session.execute(
                delete(IdempotencyRecord).where(IdempotencyRecord.expires_at <= cutoff)
            )
            return int(result.rowcount or 0)
