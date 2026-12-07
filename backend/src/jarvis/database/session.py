"""Async database engine, session factory, and Postgres RLS context helper."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from jarvis.config import Settings


def normalize_async_database_url(url: str) -> str:
    """Ensure postgresql:// URLs use asyncpg driver for SQLAlchemy async engine."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    return url


def create_db_engine(settings: Settings) -> AsyncEngine:
    url = normalize_async_database_url(settings.database_url)
    return create_async_engine(url, future=True, pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def set_rls_user(session: AsyncSession, user_id: UUID) -> None:
    """Bind app.user_id inside the current PostgreSQL transaction for RLS enforcement."""
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.user_id', :uid, true)"),
            {"uid": str(user_id)},
        )


@asynccontextmanager
async def user_scoped_transaction(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
) -> AsyncIterator[AsyncSession]:
    """Open a transaction with app.user_id set before any query executes."""
    async with session_factory() as session, session.begin():
        await set_rls_user(session, user_id)
        yield session
