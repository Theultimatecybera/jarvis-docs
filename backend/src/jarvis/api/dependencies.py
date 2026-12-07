"""FastAPI dependency providers for authentication, rate limiting, and services."""

from __future__ import annotations

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from jarvis.bridge_gateway.hub import BridgeHub
from jarvis.bridge_gateway.pairing import PairingService
from jarvis.errors import ErrorCode, JarvisError
from jarvis.monitoring.logging import device_id_var, user_id_var
from jarvis.monitoring.rate_limit import RateLimiter, RateLimitResult
from jarvis.orchestrator.auth_service import AuthService
from jarvis.orchestrator.chat_service import ChatService
from jarvis.orchestrator.task_service import TaskService
from jarvis.security.step_up import StepUpClaims, StepUpTokenService
from jarvis.security.tokens import AccessClaims, decode_access_token

_bearer = HTTPBearer(auto_error=False)


def get_request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "req_unknown"))


def get_auth_service(request: Request) -> AuthService:
    svc: AuthService = request.app.state.auth_service
    return svc


def get_chat_service(request: Request) -> ChatService:
    svc: ChatService = request.app.state.chat_service
    return svc


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


def get_step_up_service(request: Request) -> StepUpTokenService:
    svc: StepUpTokenService = request.app.state.step_up_service
    return svc


def get_pairing_service(request: Request) -> PairingService:
    svc: PairingService = request.app.state.pairing_service
    return svc


def get_task_service(request: Request) -> TaskService:
    svc: TaskService = request.app.state.task_service
    return svc


def get_bridge_hub(request: Request) -> BridgeHub:
    hub: BridgeHub = request.app.state.bridge_hub
    return hub


async def enforce_ip_rate_limit(
    request: Request,
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> RateLimitResult:
    client_host = request.client.host if request.client else "unknown"
    res = await limiter.check(f"ip:{client_host}")
    request.state.rate_limit = res
    return res


async def get_current_claims(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    auth_service: AuthService = Depends(get_auth_service),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> AccessClaims:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise JarvisError(ErrorCode.AUTH_REQUIRED, "Authentication required.")

    claims = decode_access_token(credentials.credentials, request.app.state.settings)
    await auth_service.validate_active_session(claims.user_id, claims.session_id, claims.device_id)
    res = await limiter.check(f"user:{claims.user_id}")
    request.state.rate_limit = res
    user_id_var.set(str(claims.user_id))
    device_id_var.set(str(claims.device_id) if claims.device_id else None)
    return claims


async def require_step_up(
    x_step_up_token: str | None = Header(default=None, alias="X-Step-Up-Token"),
    claims: AccessClaims = Depends(get_current_claims),
    step_up_service: StepUpTokenService = Depends(get_step_up_service),
) -> StepUpClaims:
    return step_up_service.verify(
        x_step_up_token,
        expected_user_id=claims.user_id,
        expected_session_id=claims.session_id,
    )
