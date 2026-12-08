"""Security startup tests: MockOIDCProvider APP_ENV=local guard & JWT_SECRET requirement."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from jarvis.api.app import create_app
from jarvis.config import Settings
from jarvis.security.envelopes import ServerKeyset
from jarvis.security.oidc import MockOIDCProvider, build_oidc_provider
from jarvis.security.step_up import MockStepUpProvider, build_step_up_provider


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


def test_jwt_secret_has_no_default_and_fails_in_non_local_envs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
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


def test_local_app_starts_when_object_storage_env_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("OBJECT_STORAGE_ENDPOINT", raising=False)
    monkeypatch.delenv("OBJECT_STORAGE_BUCKET", raising=False)
    db_path = tmp_path / "local_no_obj.db"
    cfg = Settings(
        _env_file=None,
        APP_ENV="local",
        DATABASE_URL=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        REDIS_URL="",
    )
    assert cfg.object_storage_endpoint is None
    assert cfg.object_storage_bucket is None

    app = create_app(settings=cfg, enable_redis=False)
    with TestClient(app) as client:
        resp = client.get("/healthz")
        assert resp.status_code == 200
        assert resp.json()["data"]["status"] == "ok"


def test_mock_step_up_and_ephemeral_signing_key_refuse_non_local() -> None:
    local_cfg = Settings(_env_file=None, APP_ENV="local")
    MockStepUpProvider(local_cfg)
    assert ServerKeyset.from_settings(local_cfg).key_id

    for env in ("test", "staging", "production"):
        cfg = Settings(
            _env_file=None,
            APP_ENV=env,
            AUTH_MODE="oidc",
            STEP_UP_MODE="mock",
            JWT_SECRET="non-local-valid-secret-at-least-32-chars",
        )
        with pytest.raises(RuntimeError, match="APP_ENV"):
            MockStepUpProvider(cfg)
        with pytest.raises(RuntimeError, match="STEP_UP_MODE"):
            build_step_up_provider(cfg)
        if env != "test":
            with pytest.raises(RuntimeError, match="ENVELOPE_SIGNING_PRIVATE_KEY_B64"):
                ServerKeyset.from_settings(cfg)


def test_dev_pair_and_run_refuses_unless_app_env_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    tools_dir = Path(__file__).resolve().parents[3] / "tools"
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    import dev_pair_and_run

    monkeypatch.delenv("APP_ENV", raising=False)
    assert dev_pair_and_run.main([]) == 1

    for env in ("test", "staging", "production"):
        monkeypatch.setenv("APP_ENV", env)
        with pytest.raises(RuntimeError, match="APP_ENV must be 'local'"):
            dev_pair_and_run.require_local_env()
        assert dev_pair_and_run.main([]) == 1
