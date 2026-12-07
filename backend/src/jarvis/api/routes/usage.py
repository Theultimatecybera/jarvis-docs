"""Usage and budget routes (GET /usage, GET /usage/budget, PUT /usage/budget)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from jarvis.api.dependencies import get_chat_service, get_current_claims, get_request_id
from jarvis.orchestrator.chat_service import ChatService
from jarvis.schemas import ApiResponse, BudgetData, UpdateBudgetRequest, UsageSummaryData
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/usage", tags=["usage"])


@router.get("", response_model=ApiResponse[UsageSummaryData])
async def get_usage(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[UsageSummaryData]:
    data = await chat_service.get_usage_summary(claims.user_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.get("/budget", response_model=ApiResponse[BudgetData])
async def get_budget(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[BudgetData]:
    data = await chat_service.get_budget(claims.user_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.put("/budget", response_model=ApiResponse[BudgetData])
async def put_budget(
    request: Request,
    req: UpdateBudgetRequest,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[BudgetData]:
    data = await chat_service.update_budget(claims.user_id, req)
    return ApiResponse(request_id=get_request_id(request), data=data)
