"""Shared OIDC stub for test-mode runs when APP_ENV=test."""

from __future__ import annotations

from uuid import UUID

from jarvis.errors import ErrorCode, JarvisError
from jarvis.schemas import LoginRequest
from jarvis.security.oidc import OIDCIdentity, OIDCProvider
from jarvis.security.step_up import StepUpProvider


class TestOIDCProvider(OIDCProvider):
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


class TestStepUpProvider(StepUpProvider):
    """Test-suite step-up stub so APP_ENV=test can run without MockStepUpProvider."""

    async def verify_assertion(self, *, user_id: UUID, method: str, assertion: str) -> None:
        if assertion != "test-step-up-valid":
            raise JarvisError(ErrorCode.PERMISSION_DENIED, "Invalid test step-up assertion.")
