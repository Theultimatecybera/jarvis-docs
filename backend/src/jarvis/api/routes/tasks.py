"""Task lifecycle, step inspection, approval/rejection, and cancellation routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request

from jarvis.api.dependencies import (
    get_current_claims,
    get_request_id,
    get_step_up_service,
    get_task_service,
)
from jarvis.orchestrator.task_service import TaskService
from jarvis.schemas import (
    ApiResponse,
    ApprovalDecisionRequest,
    TaskCreateRequest,
    TaskData,
    TaskListData,
    TaskStepListData,
)
from jarvis.security.step_up import StepUpTokenService
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


@router.post("", response_model=ApiResponse[TaskData], status_code=201)
async def create_task(
    request: Request,
    req: TaskCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskData]:
    data = await task_service.create_task(claims.user_id, req, idempotency_key=idempotency_key)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.get("", response_model=ApiResponse[TaskListData])
async def list_tasks(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskListData]:
    items = await task_service.list_tasks(claims.user_id, limit=limit)
    return ApiResponse(request_id=get_request_id(request), data=TaskListData(items=items))


@router.get("/{task_id}", response_model=ApiResponse[TaskData])
async def get_task(
    request: Request,
    task_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskData]:
    data = await task_service.get_task(claims.user_id, task_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.get("/{task_id}/steps", response_model=ApiResponse[TaskStepListData])
async def list_task_steps(
    request: Request,
    task_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskStepListData]:
    items = await task_service.list_task_steps(claims.user_id, task_id)
    return ApiResponse(request_id=get_request_id(request), data=TaskStepListData(items=items))


@router.post("/{task_id}/approve", response_model=ApiResponse[TaskData])
async def approve_task(
    request: Request,
    task_id: UUID,
    req: ApprovalDecisionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_step_up_token: str | None = Header(default=None, alias="X-Step-Up-Token"),
    claims: AccessClaims = Depends(get_current_claims),
    step_up_service: StepUpTokenService = Depends(get_step_up_service),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskData]:
    has_step_up = False
    if x_step_up_token:
        step_up_service.verify(
            x_step_up_token,
            expected_user_id=claims.user_id,
            expected_session_id=claims.session_id,
        )
        has_step_up = True
    data = await task_service.approve_task(
        claims.user_id,
        task_id,
        req,
        has_step_up=has_step_up,
        idempotency_key=idempotency_key,
    )
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.post("/{task_id}/reject", response_model=ApiResponse[TaskData])
async def reject_task(
    request: Request,
    task_id: UUID,
    req: ApprovalDecisionRequest,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskData]:
    data = await task_service.reject_task(claims.user_id, task_id, req)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.post("/{task_id}/cancel", response_model=ApiResponse[TaskData])
async def cancel_task(
    request: Request,
    task_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[TaskData]:
    data = await task_service.cancel_task(claims.user_id, task_id)
    return ApiResponse(request_id=get_request_id(request), data=data)
