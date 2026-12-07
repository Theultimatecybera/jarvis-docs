"""Security startup tests: MockOIDCProvider APP_ENV=local guard & JWT_SECRET requirement."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from jarvis.api.app import create_app
from jarvis.config import Settings
from jarvis.security.oidc import MockOIDCProvider, build_oidc_provider


def test_mock_oidc_provider_refuses_non_local_environments() -> None:
    provider = MockOIDCProvider(app_env="local")
    assert provider.app_env == "local"

    for env in ("test", "staging", "production", ""):
        with pytest.raises(RuntimeError, match="APP_ENV=local"):
            MockOIDCProvider(app_env=env)

        cfg = Settings(
            APP_ENV=env,
            AUTH_MODE="mock",
            JWT_SECRET="non-local-valid-secret-at-least-32-chars",
        )
        with pytest.raises(RuntimeError, match="APP_ENV=local"):
            build_oidc_provider(cfg)


def test_jwt_secret_has_no_default_and_fails_in_non_local_envs() -> None:
    local_cfg = Settings(_env_file=None, APP_ENV="local")
    assert local_cfg.jwt_secret is None

    for env in ("test", "staging", "production"):
        with pytest.raises(ValidationError, match="JWT_SECRET"):
            Settings(_env_file=None, APP_ENV=env)

        with pytest.raises(ValidationError, match="JWT_SECRET"):
            Settings(_env_file=None, APP_ENV=env, JWT_SECRET="replace-me")

        with pytest.raises(ValidationError, match="JWT_SECRET"):
            Settings(_env_file=None, APP_ENV=env, JWT_SECRET="too-short")

        # Even if constructed bypassing pydantic validation, create_app must fail closed
        bypassed = Settings.model_construct(
            app_env=env,
            jwt_secret=None,
            auth_mode="oidc",
            ai_provider="mock",
            database_url="sqlite+aiosqlite:///./unused.db",
            redis_url="",
            log_level="INFO",
            otel_exporter_otlp_endpoint="",
            ws_ticket_ttl_seconds=30,
            rate_limit_requests_per_minute=60,
            cors_allowed_origins="http://localhost:1420",
            auth_issuer="https://auth.example.com/",
            auth_audience="jarvis-api",
        )
        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            create_app(settings=bypassed, enable_redis=False)
