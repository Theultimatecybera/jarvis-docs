"""Emergency stop routes (API_SPECIFICATION.md section 3)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from jarvis.api.dependencies import (
    get_current_claims,
    get_request_id,
    get_task_service,
    require_step_up,
)
from jarvis.orchestrator.task_service import TaskService
from jarvis.schemas import ApiResponse, EmergencyStopData
from jarvis.security.step_up import StepUpClaims
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/emergency-stop", tags=["emergency-stop"])


@router.post("", response_model=ApiResponse[EmergencyStopData])
async def activate_emergency_stop(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[EmergencyStopData]:
    data = await task_service.activate_emergency_stop(claims.user_id)
    return ApiResponse(request_id=get_request_id(request), data=data)


@router.delete("", response_model=ApiResponse[EmergencyStopData])
async def clear_emergency_stop(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    _step_up: StepUpClaims = Depends(require_step_up),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[EmergencyStopData]:
    data = await task_service.clear_emergency_stop(claims.user_id)
    return ApiResponse(request_id=get_request_id(request), data=data)
