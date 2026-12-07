"""Step-up authentication provider interface, local mock guard, and token service."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError

from jarvis.config import Settings
from jarvis.errors import ErrorCode, JarvisError


class StepUpProvider(ABC):
    """Interface for verifying fresh user step-up assertions (WebAuthn/passkey/biometric)."""

    @abstractmethod
    async def verify_assertion(self, *, user_id: UUID, method: str, assertion: str) -> None:
        """Raise JarvisError(PERMISSION_DENIED) if the step-up assertion is invalid."""


class MockStepUpProvider(StepUpProvider):
    """Deterministic local-dev step-up provider. Refuses to initialize outside APP_ENV=local."""

    def __init__(self, settings: Settings) -> None:
        if settings.app_env != "local":
            raise RuntimeError(
                "MockStepUpProvider is strictly forbidden when APP_ENV is not 'local'."
            )
        self._settings = settings

    async def verify_assertion(self, *, user_id: UUID, method: str, assertion: str) -> None:
        if self._settings.app_env != "local":
            raise JarvisError(
                ErrorCode.PERMISSION_DENIED,
                "Mock step-up authentication is disabled outside APP_ENV=local.",
            )
        if not assertion.strip() or method not in {"mock", "passkey", "biometric"}:
            raise JarvisError(ErrorCode.PERMISSION_DENIED, "Invalid step-up assertion.")


class OIDCRequiredStepUpProvider(StepUpProvider):
    """Fail-closed placeholder until WebAuthn/OIDC acr step-up is wired in non-local envs."""

    async def verify_assertion(self, *, user_id: UUID, method: str, assertion: str) -> None:
        raise JarvisError(
            ErrorCode.PERMISSION_DENIED,
            "Step-up verification provider is not configured for this environment.",
        )


def build_step_up_provider(settings: Settings) -> StepUpProvider:
    mode = settings.step_up_mode.strip().lower()
    if mode == "mock":
        if settings.app_env != "local":
            raise RuntimeError("STEP_UP_MODE=mock is forbidden when APP_ENV != 'local'.")
        return MockStepUpProvider(settings)
    return OIDCRequiredStepUpProvider()


@dataclass(frozen=True)
class StepUpClaims:
    user_id: UUID
    session_id: UUID
    jti: str
    expires_at: datetime


class StepUpTokenService:
    """Issues and verifies short-lived X-Step-Up-Token JWTs bound to user + session."""

    def __init__(self, *, settings: Settings, provider: StepUpProvider) -> None:
        self._settings = settings
        self._provider = provider

    async def issue(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        method: str,
        assertion: str,
    ) -> tuple[str, int, datetime]:
        await self._provider.verify_assertion(user_id=user_id, method=method, assertion=assertion)
        now = datetime.now(UTC)
        ttl = self._settings.step_up_ttl_seconds
        exp = now + timedelta(seconds=ttl)
        payload: dict[str, Any] = {
            "sub": str(user_id),
            "sid": str(session_id),
            "typ": "step_up",
            "jti": str(uuid4()),
            "iss": self._settings.auth_issuer,
            "aud": self._settings.auth_audience,
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
        }
        token = str(jwt.encode(payload, self._settings.resolve_jwt_secret(), algorithm="HS256"))
        return token, ttl, exp

    def verify(
        self,
        raw_token: str | None,
        *,
        expected_user_id: UUID,
        expected_session_id: UUID,
    ) -> StepUpClaims:
        if not raw_token or not raw_token.strip():
            raise JarvisError(
                ErrorCode.PERMISSION_DENIED,
                "Fresh step-up authentication required for this action.",
            )
        try:
            payload = jwt.decode(
                raw_token.strip(),
                self._settings.resolve_jwt_secret(),
                algorithms=["HS256"],
                audience=self._settings.auth_audience,
                issuer=self._settings.auth_issuer,
            )
        except ExpiredSignatureError as exc:
            raise JarvisError(ErrorCode.PERMISSION_DENIED, "Step-up token expired.") from exc
        except InvalidTokenError as exc:
            raise JarvisError(ErrorCode.PERMISSION_DENIED, "Invalid step-up token.") from exc

        if payload.get("typ") != "step_up":
            raise JarvisError(ErrorCode.PERMISSION_DENIED, "Invalid step-up token type.")
        try:
            uid = UUID(str(payload["sub"]))
            sid = UUID(str(payload["sid"]))
            jti = str(payload["jti"])
            exp_dt = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
        except (KeyError, ValueError, TypeError) as exc:
            raise JarvisError(ErrorCode.PERMISSION_DENIED, "Malformed step-up token.") from exc

        if uid != expected_user_id or sid != expected_session_id:
            raise JarvisError(
                ErrorCode.PERMISSION_DENIED,
                "Step-up token does not match current user session.",
            )
        return StepUpClaims(user_id=uid, session_id=sid, jti=jti, expires_at=exp_dt)
