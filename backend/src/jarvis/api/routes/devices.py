"""Device record management routes (GET /devices, GET /devices/{id}, DELETE /devices/{id})."""

from __future__ import annotations

import contextlib
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from jarvis.api.dependencies import (
    enforce_ip_rate_limit,
    get_auth_service,
    get_bridge_hub,
    get_current_claims,
    get_pairing_service,
    get_request_id,
    require_step_up,
)
from jarvis.bridge_gateway.hub import BridgeHub
from jarvis.bridge_gateway.pairing import PairingService
from jarvis.orchestrator.auth_service import AuthService
from jarvis.schemas import (
    ApiResponse,
    DeviceData,
    DeviceListData,
    DevicePairConfirmData,
    DevicePairConfirmRequest,
    DevicePairData,
    DevicePairRequest,
)
from jarvis.security.step_up import StepUpClaims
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


@router.post("/pair", response_model=ApiResponse[DevicePairData], status_code=201)
async def create_pairing(
    request: Request,
    req: DevicePairRequest,
    claims: AccessClaims = Depends(get_current_claims),
    _step_up: StepUpClaims = Depends(require_step_up),
    pairing_service: PairingService = Depends(get_pairing_service),
) -> ApiResponse[DevicePairData]:
    token, expires_in, expires_at = await pairing_service.create_pairing(
        user_id=claims.user_id,
        session_id=claims.session_id,
        device_name=req.device_name,
        platform=req.platform,
    )
    return ApiResponse(
        request_id=get_request_id(request),
        data=DevicePairData(pairing_token=token, expires_in=expires_in, expires_at=expires_at),
    )


@router.post("/pair/confirm", response_model=ApiResponse[DevicePairConfirmData])
async def confirm_pairing(
    request: Request,
    req: DevicePairConfirmRequest,
    _rl: object = Depends(enforce_ip_rate_limit),
    pairing_service: PairingService = Depends(get_pairing_service),
) -> ApiResponse[DevicePairConfirmData]:
    result = await pairing_service.confirm_pairing(
        pairing_token=req.pairing_token,
        public_key_b64=req.public_key,
        device_name=req.device_name,
        platform=req.platform,
    )
    return ApiResponse(
        request_id=get_request_id(request),
        data=DevicePairConfirmData.model_validate(result),
    )


@router.delete("/{device_id}", response_model=ApiResponse[DeviceData])
async def revoke_device(
    request: Request,
    device_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    auth_service: AuthService = Depends(get_auth_service),
    bridge_hub: BridgeHub = Depends(get_bridge_hub),
) -> ApiResponse[DeviceData]:
    item = await auth_service.revoke_device(claims.user_id, device_id)
    sess = bridge_hub.get_session(device_id)
    if sess is not None:
        await bridge_hub.send_frame(device_id, {"v": 1, "type": "bridge.revoked"})
        with contextlib.suppress(Exception):
            await sess.websocket.close(code=4401, reason="Device revoked")
        await bridge_hub.unregister(device_id, sess.websocket)
    return ApiResponse(request_id=get_request_id(request), data=item)
