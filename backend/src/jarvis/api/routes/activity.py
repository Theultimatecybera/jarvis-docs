"""Activity execution log routes (GET /activity, GET /activity/{id})."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from jarvis.api.dependencies import get_chat_service, get_current_claims, get_request_id
from jarvis.orchestrator.chat_service import ChatService
from jarvis.schemas import ActivityListData, ActivityLogData, ApiResponse
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/activity", tags=["activity"])


@router.get("", response_model=ApiResponse[ActivityListData])
async def list_activity(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[ActivityListData]:
    items = await chat_service.list_activity(claims.user_id, limit=limit)
    return ApiResponse(request_id=get_request_id(request), data=ActivityListData(items=items))


@router.get("/{log_id}", response_model=ApiResponse[ActivityLogData])
async def get_activity(
    request: Request,
    log_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[ActivityLogData]:
    item = await chat_service.get_activity(claims.user_id, log_id)
    return ApiResponse(request_id=get_request_id(request), data=item)
