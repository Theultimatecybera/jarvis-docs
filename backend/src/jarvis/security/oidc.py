"""OIDC authentication provider interface and local development mock provider."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from jarvis.config import Settings
from jarvis.errors import ErrorCode, JarvisError
from jarvis.schemas import LoginRequest


@dataclass(frozen=True)
class OIDCIdentity:
    subject: str
    email: str
    display_name: str
    locale: str = "en"


class OIDCProvider(ABC):
    """Provider-neutral OIDC authentication interface (ADR-007)."""

    @abstractmethod
    async def authenticate(self, req: LoginRequest) -> OIDCIdentity:
        """Verify credentials / authorization code and return verified OIDC identity."""


class MockOIDCProvider(OIDCProvider):
    """Local development OIDC provider; strictly refuses to start unless APP_ENV=local."""

    def __init__(self, *, app_env: str) -> None:
        if app_env != "local":
            raise RuntimeError("MockOIDCProvider may only be used when APP_ENV=local")
        self.app_env = app_env

    async def authenticate(self, req: LoginRequest) -> OIDCIdentity:
        email = (req.email or "").strip().lower()
        code = (req.authorization_code or "").strip()
        if not email and not code:
            raise JarvisError(
                ErrorCode.AUTH_REQUIRED,
                "Provide email or authorization_code for local OIDC sign-in.",
            )
        resolved_email = email or f"{code}@jarvis.local"
        display_name = (req.display_name or resolved_email.split("@")[0].title()).strip()
        return OIDCIdentity(
            subject=f"mock-oidc:{resolved_email}",
            email=resolved_email,
            display_name=display_name,
            locale="en",
        )


class HTTPXOAuthOIDCProvider(OIDCProvider):
    """Managed OIDC provider using standard OIDC discovery + userinfo/code exchange."""

    def __init__(self, settings: Settings) -> None:
        self.issuer = settings.auth_issuer.rstrip("/")
        self.audience = settings.auth_audience

    async def authenticate(self, req: LoginRequest) -> OIDCIdentity:
        if not req.authorization_code:
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "OIDC authorization_code is required.")
        discovery_url = f"{self.issuer}/.well-known/openid-configuration"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                disc = await client.get(discovery_url)
                disc.raise_for_status()
                userinfo_endpoint = disc.json().get("userinfo_endpoint")
                if not userinfo_endpoint:
                    raise JarvisError(
                        ErrorCode.PROVIDER_UNAVAILABLE,
                        "OIDC provider metadata missing userinfo_endpoint.",
                    )
                resp = await client.get(
                    str(userinfo_endpoint),
                    headers={"Authorization": f"Bearer {req.authorization_code}"},
                )
                if resp.status_code == 401:
                    raise JarvisError(ErrorCode.AUTH_REQUIRED, "OIDC assertion rejected.")
                resp.raise_for_status()
                claims = resp.json()
        except JarvisError:
            raise
        except httpx.HTTPError as exc:
            raise JarvisError(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "Identity provider is currently unavailable.",
            ) from exc

        sub = claims.get("sub")
        email = claims.get("email")
        if not sub or not email:
            raise JarvisError(ErrorCode.AUTH_REQUIRED, "OIDC claims missing required sub/email.")
        return OIDCIdentity(
            subject=str(sub),
            email=str(email).lower(),
            display_name=str(claims.get("name") or email),
            locale=str(claims.get("locale") or "en"),
        )


def build_oidc_provider(settings: Settings) -> OIDCProvider:
    """Select OIDC provider cleanly while failing closed outside APP_ENV=local."""
    if settings.auth_mode == "mock":
        return MockOIDCProvider(app_env=settings.app_env)
    return HTTPXOAuthOIDCProvider(settings)
