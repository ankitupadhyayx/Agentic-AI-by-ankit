"""SQLAlchemy 2.x database engine, connection pooling, and session lifecycle management."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, MetaData, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

_NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared SQLAlchemy 2.x declarative base with deterministic constraint names."""

    metadata = MetaData(naming_convention=_NAMING_CONVENTION)


def normalize_database_url(database_url: str) -> str:
    """Ensure bare PostgreSQL URLs use the installed psycopg v3 driver."""
    cleaned = database_url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


def create_db_engine(
    database_url: str,
    *,
    echo: bool = False,
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_timeout: float = 15.0,
    pool_recycle: int = 1800,
    connect_timeout: int = 5,
    statement_timeout_ms: int = 15000,
) -> Engine:
    """Create a hardened SQLAlchemy engine for PostgreSQL or SQLite lazily."""
    normalized_url = normalize_database_url(database_url)
    kwargs: dict[str, Any] = {"echo": echo}
    if normalized_url.startswith("sqlite"):
        kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": float(connect_timeout),
        }
        if ":memory:" in normalized_url:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = pool_size
        kwargs["max_overflow"] = max_overflow
        kwargs["pool_timeout"] = pool_timeout
        kwargs["pool_recycle"] = pool_recycle
        kwargs["connect_args"] = {
            "connect_timeout": connect_timeout,
            "options": f"-c statement_timeout={statement_timeout_ms}",
        }

    return create_engine(normalized_url, **kwargs)


class DatabaseManager:
    """Encapsulates engine lifecycle, pooled session creation, and health verification."""

    def __init__(
        self,
        database_url: str,
        *,
        echo: bool = False,
        pool_size: int = 5,
        max_overflow: int = 10,
        pool_timeout: float = 15.0,
        pool_recycle: int = 1800,
        connect_timeout: int = 5,
        statement_timeout_ms: int = 15000,
    ) -> None:
        self.database_url = database_url
        self.engine = create_db_engine(
            database_url,
            echo=echo,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_recycle=pool_recycle,
            connect_timeout=connect_timeout,
            statement_timeout_ms=statement_timeout_ms,
        )
        self._session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    @property
    def backend_name(self) -> str:
        return self.engine.url.get_backend_name()

    def create_session(self) -> Session:
        """Instantiate a new SQLAlchemy Session."""
        return self._session_factory()

    @contextmanager
    def session_scope(self) -> Generator[Session, None, None]:
        """Provide a transactional scope rolling back safely on exception."""
        session = self.create_session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def check_health(self) -> bool:
        """Verify database reachability with a lightweight SELECT 1 query."""
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except SQLAlchemyError:
            return False

    def pool_status(self) -> dict[str, Any]:
        """Return safe non-secret connection pool metrics."""
        pool = self.engine.pool
        info: dict[str, Any] = {"backend": self.backend_name}
        for attr in ("size", "checkedin", "checkedout", "overflow"):
            fn = getattr(pool, attr, None)
            if callable(fn):
                try:
                    info[attr] = int(fn())
                except Exception:
                    pass
        return info

    def dispose(self) -> None:
        """Release pooled database connections cleanly on shutdown."""
        self.engine.dispose()
