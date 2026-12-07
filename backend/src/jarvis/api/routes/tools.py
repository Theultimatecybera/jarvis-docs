"""Tool discovery and user tool permission routes (API_SPECIFICATION.md section 8)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from jarvis.api.dependencies import get_current_claims, get_request_id, get_task_service
from jarvis.orchestrator.task_service import TaskService
from jarvis.schemas import (
    ApiResponse,
    ToolListData,
    ToolPermissionData,
    ToolPermissionListData,
    ToolPermissionUpdateRequest,
)
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1", tags=["tools"])


@router.get("/tools", response_model=ApiResponse[ToolListData])
async def list_tools(
    request: Request,
    _claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[ToolListData]:
    items = await task_service.list_tools()
    return ApiResponse(request_id=get_request_id(request), data=ToolListData(items=items))


@router.get("/tool-permissions", response_model=ApiResponse[ToolPermissionListData])
async def list_tool_permissions(
    request: Request,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[ToolPermissionListData]:
    items = await task_service.list_tool_permissions(claims.user_id)
    return ApiResponse(
        request_id=get_request_id(request),
        data=ToolPermissionListData(items=items),
    )


@router.put("/tool-permissions/{tool_id}", response_model=ApiResponse[ToolPermissionData])
async def update_tool_permission(
    request: Request,
    tool_id: str,
    req: ToolPermissionUpdateRequest,
    claims: AccessClaims = Depends(get_current_claims),
    task_service: TaskService = Depends(get_task_service),
) -> ApiResponse[ToolPermissionData]:
    data = await task_service.upsert_tool_permission(claims.user_id, tool_id, req)
    return ApiResponse(request_id=get_request_id(request), data=data)
