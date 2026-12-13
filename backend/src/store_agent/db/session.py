"""SQLAlchemy 2.0 engine and session management (MySQL 8.0 / SQLite compatible)."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

CHINA_TZ = timezone(timedelta(hours=8))


def now_cn() -> datetime:
    """Return current timezone-aware datetime in UTC+8 (Asia/Shanghai)."""
    return datetime.now(CHINA_TZ)


def format_dt(dt: datetime | None) -> str | None:
    """Serialize a datetime object consistently to ISO 8601 (+08:00)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CHINA_TZ)
    return dt.astimezone(CHINA_TZ).isoformat(timespec="seconds")


class Base(DeclarativeBase):
    """Declarative base for all Smart Store Agent ORM tables."""


class DatabaseManager:
    """Encapsulates SQLAlchemy Engine and SessionLocal for clean app/test isolation."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine = self._build_engine(database_url)
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    @staticmethod
    def _build_engine(database_url: str) -> Engine:
        lower = database_url.lower()
        if lower.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
            if ":memory:" in lower:
                engine = create_engine(
                    database_url,
                    connect_args=connect_args,
                    poolclass=StaticPool,
                    future=True,
                )
            else:
                engine = create_engine(
                    database_url,
                    connect_args=connect_args,
                    future=True,
                )

            @event.listens_for(engine, "connect")
            def _set_sqlite_pragma(dbapi_conn, _connection_record):  # type: ignore[no-untyped-def]
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.close()

            return engine

        return create_engine(
            database_url,
            pool_pre_ping=True,
            pool_recycle=1800,
            future=True,
        )

    def create_all(self) -> None:
        # Ensure models are imported before creating metadata
        from store_agent.db import models  # noqa: F401

        Base.metadata.create_all(bind=self.engine)

    @contextmanager
    def session_scope(self) -> Generator[Session, None, None]:
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()
