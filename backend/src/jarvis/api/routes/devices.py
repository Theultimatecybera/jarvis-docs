"""Device record management routes (GET /devices, GET /devices/{id}, DELETE /devices/{id})."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from jarvis.api.dependencies import get_auth_service, get_current_claims, get_request_id
from jarvis.orchestrator.auth_service import AuthService
from jarvis.schemas import ApiResponse, DeviceData, DeviceListData
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


@router.get("", response_model=ApiResponse[DeviceListData])
async def list_devices(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[DeviceListData]:
    items = await auth_service.list_devices(claims.user_id, limit=limit)
    return ApiResponse(request_id=get_request_id(request), data=DeviceListData(items=items))


@router.get("/{device_id}", response_model=ApiResponse[DeviceData])
async def get_device(
    request: Request,
    device_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[DeviceData]:
    item = await auth_service.get_device(claims.user_id, device_id)
    return ApiResponse(request_id=get_request_id(request), data=item)


@router.delete("/{device_id}", response_model=ApiResponse[DeviceData])
async def revoke_device(
    request: Request,
    device_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
) -> ApiResponse[DeviceData]:
    item = await auth_service.revoke_device(claims.user_id, device_id)
    return ApiResponse(request_id=get_request_id(request), data=item)
