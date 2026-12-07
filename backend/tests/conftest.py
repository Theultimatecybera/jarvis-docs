"""Shared pytest fixtures for unit, integration, and CI PostgreSQL tests."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from jarvis.ai.providers import MockAIProvider
from jarvis.api.app import create_app
from jarvis.config import Settings
from jarvis.database.models import Base
from jarvis.database.session import normalize_async_database_url
from jarvis.errors import ErrorCode, JarvisError
from jarvis.schemas import LoginRequest
from jarvis.security.oidc import OIDCIdentity, OIDCProvider

_SKIPPED_TESTS: list[str] = []


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped:
        _SKIPPED_TESTS.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1" and _SKIPPED_TESTS:
        print("\nERROR: Tests were skipped while REQUIRE_POSTGRES_TESTS=1:")
        for nodeid in _SKIPPED_TESTS:
            print(f" - {nodeid}")
        if exitstatus == 0:
            session.exitstatus = 1


class _TestOIDCProvider(OIDCProvider):
    """Test-suite OIDC stub so non-local APP_ENV=test can run without MockOIDCProvider."""

    async def authenticate(self, req: LoginRequest) -> OIDCIdentity:
        email = (req.email or "").strip().lower()
        code = (req.authorization_code or "").strip()
        if not email and not code:
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "Test credentials required.")
        resolved_email = email or f"{code}@jarvis.local"
        display_name = (req.display_name or resolved_email.split("@")[0].title()).strip()
        return OIDCIdentity(
            subject=f"test-oidc:{resolved_email}",
            email=resolved_email,
            display_name=display_name,
            locale="en",
        )


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    env_db = os.environ.get("DATABASE_URL", "")
    is_pg = env_db.startswith("postgres")
    db_url = (
        normalize_async_database_url(env_db)
        if is_pg
        else f"sqlite+aiosqlite:///{(tmp_path / 'test_jarvis.db').as_posix()}"
    )
    return Settings(
        APP_ENV="test",
        DATABASE_URL=db_url,
        DATABASE_ADMIN_URL=os.environ.get("DATABASE_ADMIN_URL"),
        REDIS_URL=os.environ.get("REDIS_URL", "") if is_pg else "",
        AUTH_MODE="oidc",
        JWT_SECRET="test-only-jwt-secret-with-at-least-32-chars",
        AI_PROVIDER="mock",
        DEFAULT_MONTHLY_BUDGET="25.00",
        RATE_LIMIT_REQUESTS_PER_MINUTE=1000,
    )


@pytest.fixture
async def db_engine(test_settings: Settings) -> AsyncIterator[AsyncEngine]:
    is_pg = test_settings.database_url.startswith("postgres")
    engine = create_async_engine(test_settings.database_url, future=True, poolclass=NullPool)
    if not is_pg:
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
        oidc_provider=_TestOIDCProvider(),
        enable_redis=bool(test_settings.redis_url),
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
