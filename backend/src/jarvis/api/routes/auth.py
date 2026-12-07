"""Authentication routes (API_SPECIFICATION.md section 1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from jarvis.api.dependencies import (
    enforce_ip_rate_limit,
    get_auth_service,
    get_current_claims,
    get_request_id,
    get_step_up_service,
)
from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.auth_service import AuthService
from jarvis.schemas import (
    ApiResponse,
    AuthTokensData,
    LoginRequest,
    RefreshRequest,
    StepUpData,
    StepUpRequest,
    WsTicketData,
)
from jarvis.security.step_up import StepUpTokenService
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/register", response_model=ApiResponse[AuthTokensData])
async def register(
    request: Request,
    req: LoginRequest,
    _rl: object = Depends(enforce_ip_rate_limit),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[AuthTokensData]:
    if not request.app.state.settings.allow_registration:
        raise JarvisError(
            ErrorCode.PERMISSION_DENIED,
            "Self-registration is disabled. Contact the workspace owner.",
        )
    data = await auth_service.login(req)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.post("/login", response_model=ApiResponse[AuthTokensData])
async def login(
    request: Request,
    req: LoginRequest,
    _rl: object = Depends(enforce_ip_rate_limit),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[AuthTokensData]:
    data = await auth_service.login(req)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.post("/refresh", response_model=ApiResponse[AuthTokensData])
async def refresh(
    request: Request,
    req: RefreshRequest,
    _rl: object = Depends(enforce_ip_rate_limit),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[AuthTokensData]:
    data = await auth_service.refresh(req.refresh_token)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.post("/logout", response_model=ApiResponse[dict[str, bool]])
async def logout(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[dict[str, bool]]:
    await auth_service.logout(claims.user_id, claims.session_id, claims.device_id)
    return ApiResponse(request_id=get_request_id(request), data={"revoked": True})


@router.post("/ws-ticket", response_model=ApiResponse[WsTicketData])
async def ws_ticket(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[WsTicketData]:
    data = await auth_service.issue_ws_ticket(claims.user_id, claims.session_id, claims.device_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.post("/step-up", response_model=ApiResponse[StepUpData])
async def step_up(
    request: Request,
    req: StepUpRequest,
    claims: AccessClaims = Depends(get_current_claims),
    step_up_service: StepUpTokenService = Depends(get_step_up_service),
) -> ApiResponse[StepUpData]:
    token, expires_in, expires_at = await step_up_service.issue(
        user_id=claims.user_id,
        session_id=claims.session_id,
        method=req.method,
        assertion=req.assertion,
    )
    return ApiResponse(
        request_id=get_request_id(request),
        data=StepUpData(step_up_token=token, expires_in=expires_in, expires_at=expires_at),
    )
