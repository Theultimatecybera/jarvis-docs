"""Shared pytest fixtures for unit and integration tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from jarvis.ai.providers import MockAIProvider
from jarvis.api.app import create_app
from jarvis.config import Settings
from jarvis.database.models import Base


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "test_jarvis.db"
    return Settings(
        APP_ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        REDIS_URL="",
        AUTH_MODE="mock",
        JWT_SECRET="test-only-jwt-secret-with-at-least-32-chars",
        AI_PROVIDER="mock",
        DEFAULT_MONTHLY_BUDGET="25.00",
        RATE_LIMIT_REQUESTS_PER_MINUTE=1000,
    )


@pytest.fixture
async def db_engine(test_settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(test_settings.database_url, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def app(test_settings: Settings, db_engine: AsyncEngine) -> FastAPI:
    return create_app(
        settings=test_settings,
        engine=db_engine,
        ai_provider=MockAIProvider(),
        enable_redis=False,
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
