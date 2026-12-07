"""User settings routes (GET /settings, PATCH /settings)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from jarvis.api.dependencies import get_chat_service, get_current_claims, get_request_id
from jarvis.orchestrator.chat_service import ChatService
from jarvis.schemas import ApiResponse, UpdateUserSettingsRequest, UserSettingsData
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


@router.get("", response_model=ApiResponse[UserSettingsData])
async def get_settings(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[UserSettingsData]:
    data = await chat_service.get_settings(claims.user_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.patch("", response_model=ApiResponse[UserSettingsData])
async def patch_settings(
    request: Request,
    req: UpdateUserSettingsRequest,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[UserSettingsData]:
    data = await chat_service.update_settings(claims.user_id, req)
    return ApiResponse(request_id=get_request_id(request), data=data)
