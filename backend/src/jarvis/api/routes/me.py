"""Profile routes (GET /me, PATCH /me)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from jarvis.api.dependencies import get_auth_service, get_current_claims, get_request_id
from jarvis.orchestrator.auth_service import AuthService
from jarvis.schemas import ApiResponse, UpdateProfileRequest, UserProfileData
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1", tags=["me"])


@router.get("/me", response_model=ApiResponse[UserProfileData])
async def get_me(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[UserProfileData]:
    data = await auth_service.get_profile(claims.user_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.patch("/me", response_model=ApiResponse[UserProfileData])
async def patch_me(
    request: Request,
    req: UpdateProfileRequest,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[UserProfileData]:
    data = await auth_service.update_profile(claims.user_id, req)
    return ApiResponse(request_id=get_request_id(request), data=data)
