from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings
from app.core.logging_setup import bind_logger, logger
from app.core.metrics import DB_CONNECTIONS_OPEN, DB_CONNECTIONS_POOL_USED, DB_QUERY_DURATION
from app.core.tracing import annotate_span, get_tracer, set_span_outcome


class Base(DeclarativeBase):
    pass


class _Database:
    def __init__(self) -> None:
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None
        self._tracer = get_tracer("tantra.db")

    def init(self) -> None:
        if self._engine is not None:
            return
        url = settings.db.url
        connect_args: dict[str, Any] = {}
        if settings.db.driver == "sqlite":
            connect_args["check_same_thread"] = False
        try:
            self._engine = create_async_engine(
                url,
                echo=settings.db.echo,
                pool_size=settings.db.pool_size if settings.db.driver != "sqlite" else 5,
                max_overflow=settings.db.max_overflow if settings.db.driver != "sqlite" else 10,
                pool_recycle=settings.db.pool_recycle,
                pool_pre_ping=True,
                future=True,
                connect_args=connect_args,
            )
            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
            logger.info("Database engine initialized", extra={"driver": settings.db.driver})
        except Exception as exc:
            logger.error("Failed to initialize database engine", exc_info=True)
            raise

    @property
    def engine(self) -> AsyncEngine:
        if self._engine is None:
            self.init()
        assert self._engine is not None
        return self._engine

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection]:
        conn: AsyncConnection | None = None
        try:
            async with self.engine.connect() as c:
                conn = c
                DB_CONNECTIONS_OPEN.inc()
                try:
                    yield c
                finally:
                    DB_CONNECTIONS_OPEN.dec()
        finally:
            pass

    @asynccontextmanager
    async def session(self, operation: str = "generic") -> AsyncIterator[AsyncSession]:
        if self._session_factory is None:
            self.init()
        assert self._session_factory is not None
        import time

        start = time.perf_counter()
        DB_CONNECTIONS_POOL_USED.inc()
        try:
            with self._tracer.start_as_current_span(f"db.{operation}") as span:
                annotate_span(span, db_driver=settings.db.driver, db_operation=operation)
                async with self._session_factory() as s:
                    try:
                        yield s
                        await s.commit()
                        set_span_outcome(span, True)
                    except Exception:
                        await s.rollback()
                        set_span_outcome(span, False)
                        raise
        finally:
            DB_CONNECTIONS_POOL_USED.dec()
            dur = time.perf_counter() - start
            DB_QUERY_DURATION.labels(operation=operation).observe(dur)

    async def health(self) -> bool:
        try:
            async with self.connection() as conn:
                (await conn.exec_driver_sql("SELECT 1")).one_or_none()
            return True
        except Exception as exc:
            logger.warning("DB health check failed", exc_info=True)
            return False

    async def create_tables(self) -> None:
        if settings.db.driver != "sqlite":
            logger.warning("Skipping auto table creation for non-sqlite driver. Use alembic.")
            return
        from app.models import __all_models__  # noqa: F401

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database tables ensured")

    async def close(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
            logger.info("Database engine disposed")


db = _Database()


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with db.session() as s:
        yield s
