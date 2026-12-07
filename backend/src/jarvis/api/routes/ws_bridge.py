"""WebSocket /ws/v1/bridge route for outbound paired desktop bridge connections."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from jarvis.bridge_gateway.hub import BridgeHub
from jarvis.database.models import User
from jarvis.database.repositories import AuditLogRepository
from jarvis.database.session import set_rls_user
from jarvis.errors import JarvisError
from jarvis.orchestrator.chat_service import ChatService
from jarvis.orchestrator.task_service import TaskService
from jarvis.schemas import WsServerEvent

router = APIRouter(tags=["bridge-ws"])


@router.websocket("/ws/v1/bridge")
async def bridge_ws(ws: WebSocket) -> None:
    # Strictly forbid user bearer/query tokens on bridge endpoint
    auth_header = ws.headers.get("authorization", "")
    if auth_header or "token" in ws.query_params or "ticket" in ws.query_params:
        await ws.close(code=4401, reason="Bridge must authenticate with device key, not user token")
        return

    bridge_hub: BridgeHub = ws.app.state.bridge_hub
    task_service: TaskService = ws.app.state.task_service
    chat_service: ChatService = ws.app.state.chat_service

    try:
        user_id, device_id, public_key = await bridge_hub.authenticate_handshake(
            session_factory=ws.app.state.session_factory,
            user_id_raw=ws.headers.get("x-user-id", ""),
            device_id_raw=ws.headers.get("x-device-id", ""),
            timestamp_raw=ws.headers.get("x-device-timestamp", ""),
            nonce=ws.headers.get("x-device-nonce", ""),
            signature_b64=ws.headers.get("x-device-signature", ""),
        )
    except JarvisError as exc:
        await ws.close(code=4401, reason=exc.message[:120])
        return

    await ws.accept()
    session = await bridge_hub.register(
        user_id=user_id,
        device_id=device_id,
        public_key=public_key,
        websocket=ws,
    )

    # Sync emergency stop state immediately on bridge connect
    async with ws.app.state.session_factory() as db, db.begin():
        await set_rls_user(db, user_id)
        user_row = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
        estop_active = user_row.emergency_stop_at is not None
        await AuditLogRepository().append(
            db,
            user_id=user_id,
            device_id=device_id,
            action="bridge.connected",
            outcome="SUCCEEDED",
            metadata={"estop_active": estop_active},
        )

    await ws.send_json(
        {
            "v": 1,
            "type": "bridge.estop",
            "active": estop_active,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )
    await chat_service.event_buffer.publish(
        user_id,
        WsServerEvent(
            type="device.status",
            event_id=f"evt_{uuid4().hex}",
            seq=0,
            timestamp=datetime.now(UTC),
            payload={"device_id": str(device_id), "status": "online"},
        ),
    )

    try:
        while True:
            frame = await ws.receive_json()
            if not isinstance(frame, dict):
                continue
            msg_type = frame.get("type")
            if msg_type == "bridge.hello":
                apps = frame.get("installed_apps")
                if isinstance(apps, list):
                    session.installed_apps = apps
                await ws.send_json({"v": 1, "type": "bridge.ack", "device_id": str(device_id)})
            elif msg_type == "bridge.ping":
                await ws.send_json(
                    {"v": 1, "type": "bridge.pong", "timestamp": datetime.now(UTC).isoformat()}
                )
            elif msg_type == "tool.result":
                try:
                    await task_service.handle_bridge_tool_result(
                        user_id=user_id,
                        device_id=device_id,
                        public_key=public_key,
                        frame=frame,
                    )
                except JarvisError as exc:
                    await ws.send_json(
                        {
                            "v": 1,
                            "type": "bridge.error",
                            "code": exc.code.value,
                            "message": exc.message,
                        }
                    )
    except WebSocketDisconnect:
        pass
    finally:
        await bridge_hub.unregister(device_id, ws)
        await chat_service.event_buffer.publish(
            user_id,
            WsServerEvent(
                type="device.status",
                event_id=f"evt_{uuid4().hex}",
                seq=0,
                timestamp=datetime.now(UTC),
                payload={"device_id": str(device_id), "status": "offline"},
            ),
        )
