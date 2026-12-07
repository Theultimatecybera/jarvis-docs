"""Approval inbox and inspection routes (API_SPECIFICATION.md section 3)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from jarvis.api.dependencies import get_current_claims, get_request_id, get_task_service
from jarvis.orchestrator.task_service import TaskService
from jarvis.schemas import ApiResponse, ApprovalData, ApprovalListData
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


@router.get("", response_model=ApiResponse[ApprovalListData])
async def list_approvals(
    request: Request,
    status: str | None = Query(default="PENDING"),
    limit: int = Query(default=50, ge=1, le=100),
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[ApprovalListData]:
    items = await task_service.list_approvals(claims.user_id, status=status, limit=limit)
    return ApiResponse(request_id=get_request_id(request), data=ApprovalListData(items=items))


@router.get("/{approval_id}", response_model=ApiResponse[ApprovalData])
async def get_approval(
    request: Request,
    approval_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[ApprovalData]:
    item = await task_service.get_approval(claims.user_id, approval_id)
    return ApiResponse(request_id=get_request_id(request), data=item)
