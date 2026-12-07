"""WebSocket /ws/v1/session route (API_SPECIFICATION.md section 10)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.auth_service import AuthService
from jarvis.orchestrator.chat_service import ChatService
from jarvis.orchestrator.task_service import TaskService
from jarvis.schemas import MessageCreateRequest, WsClientMessage, WsServerEvent

router = APIRouter(tags=["websocket"])


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def _send_error(
    ws: WebSocket,
    *,
    seq_counter: list[int],
    code: ErrorCode,
    message: str,
    retryable: bool,
) -> None:
    seq_counter[0] += 1
    ev = WsServerEvent(
        type="error",
        event_id=f"evt_{uuid4().hex}",
        seq=seq_counter[0],
        timestamp=_utcnow(),
        payload={"code": code.value, "message": message, "retryable": retryable},
    )
    await ws.send_json(ev.model_dump(mode="json"))


@router.websocket("/ws/v1/session")
async def session_ws(ws: WebSocket) -> None:
    # Reject raw bearer tokens in URL per SECURITY_DESIGN.md section 3
    if "token" in ws.query_params or "access_token" in ws.query_params:
        await ws.close(code=4401, reason="Tokens in URL are forbidden; use ws-ticket")
        return

    ticket = ws.query_params.get("ticket", "")
    auth_service: AuthService = ws.app.state.auth_service
    chat_service: ChatService = ws.app.state.chat_service

    try:
        claims = await auth_service.consume_ws_ticket(ticket)
    except JarvisError:
        await ws.close(code=4401, reason="Invalid or expired WebSocket ticket")
        return

    await ws.accept()
    chat_service.event_buffer.register_socket(claims.user_id, ws)
    seq_counter = [0]

    # Support reconnect replay via query param (last_event_id)
    initial_last_id = ws.query_params.get("last_event_id")
    if initial_last_id:
        missed = await chat_service.event_buffer.events_after(claims.user_id, initial_last_id)
        for ev in missed:
            seq_counter[0] += 1
            replayed = ev.model_copy(update={"seq": seq_counter[0]})
            await ws.send_json(replayed.model_dump(mode="json"))

    try:
        while True:
            raw = await ws.receive_json()
            try:
                client_msg = WsClientMessage.model_validate(raw)
            except ValidationError:
                await _send_error(
                    ws,
                    seq_counter=seq_counter,
                    code=ErrorCode.VALIDATION_ERROR,
                    message="Invalid WebSocket event schema.",
                    retryable=False,
                )
                continue

            if client_msg.type == "session.ping":
                resume_id = client_msg.last_event_id
                if resume_id:
                    missed = await chat_service.event_buffer.events_after(claims.user_id, resume_id)
                    for ev in missed:
                        seq_counter[0] += 1
                        replayed = ev.model_copy(update={"seq": seq_counter[0]})
                        await ws.send_json(replayed.model_dump(mode="json"))
                continue

            if client_msg.type == "voice.activity":
                await _send_error(
                    ws,
                    seq_counter=seq_counter,
                    code=ErrorCode.CONFLICT,
                    message="Voice is not enabled in this slice.",
                    retryable=False,
                )
                continue

            if client_msg.type == "task.cancel":
                if client_msg.task_id is None:
                    await _send_error(
                        ws,
                        seq_counter=seq_counter,
                        code=ErrorCode.VALIDATION_ERROR,
                        message="task_id is required for task.cancel.",
                        retryable=False,
                    )
                    continue
                task_service: TaskService = ws.app.state.task_service
                try:
                    await task_service.cancel_task(claims.user_id, client_msg.task_id)
                except JarvisError as exc:
                    await _send_error(
                        ws,
                        seq_counter=seq_counter,
                        code=exc.code,
                        message=exc.message,
                        retryable=exc.retryable,
                    )
                continue

            # message.create
            if client_msg.conversation_id is None:
                await _send_error(
                    ws,
                    seq_counter=seq_counter,
                    code=ErrorCode.VALIDATION_ERROR,
                    message="conversation_id is required for message.create.",
                    retryable=False,
                )
                continue

            try:
                msg_req = MessageCreateRequest.model_validate(client_msg.payload)
            except ValidationError:
                await _send_error(
                    ws,
                    seq_counter=seq_counter,
                    code=ErrorCode.VALIDATION_ERROR,
                    message="Invalid message.create payload.",
                    retryable=False,
                )
                continue

            try:
                async for ev in chat_service.stream_message_ws(
                    user_id=claims.user_id,
                    conversation_id=client_msg.conversation_id,
                    req=msg_req,
                    seq_counter=seq_counter,
                ):
                    await ws.send_json(ev.model_dump(mode="json"))
            except JarvisError as exc:
                await _send_error(
                    ws,
                    seq_counter=seq_counter,
                    code=exc.code,
                    message=exc.message,
                    retryable=exc.retryable,
                )
    except WebSocketDisconnect:
        return
    finally:
        chat_service.event_buffer.unregister_socket(claims.user_id, ws)
