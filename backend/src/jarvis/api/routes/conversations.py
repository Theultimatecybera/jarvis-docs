"""Conversation and message REST routes (API_SPECIFICATION.md section 2)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request

from jarvis.api.dependencies import get_chat_service, get_current_claims, get_request_id
from jarvis.errors import ErrorCode, JarvisError
from jarvis.orchestrator.chat_service import ChatService
from jarvis.schemas import (
    ApiResponse,
    ConversationCreateRequest,
    ConversationData,
    ConversationListData,
    ConversationUpdateRequest,
    MessageCreateRequest,
    MessageExchangeData,
    MessageListData,
)
from jarvis.security.tokens import AccessClaims

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


@router.post("", response_model=ApiResponse[ConversationData], status_code=201)
async def create_conversation(
    request: Request,
    req: ConversationCreateRequest,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[ConversationData]:
    conv = await chat_service.create_conversation(claims.user_id, req)
    return ApiResponse(request_id=get_request_id(request), data=conv)


@router.get("", response_model=ApiResponse[ConversationListData])
async def list_conversations(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[ConversationListData]:
    items = await chat_service.list_conversations(claims.user_id, limit=limit)
    return ApiResponse(
        request_id=get_request_id(request),
        data=ConversationListData(items=items),
    )


@router.get("/{conversation_id}", response_model=ApiResponse[ConversationData])
async def get_conversation(
    request: Request,
    conversation_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[ConversationData]:
    conv = await chat_service.get_conversation(claims.user_id, conversation_id)
    return ApiResponse(request_id=get_request_id(request), data=conv)


@router.patch("/{conversation_id}", response_model=ApiResponse[ConversationData])
async def update_conversation(
    request: Request,
    conversation_id: UUID,
    req: ConversationUpdateRequest,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[ConversationData]:
    conv = await chat_service.update_conversation(claims.user_id, conversation_id, req)
    return ApiResponse(request_id=get_request_id(request), data=conv)


@router.delete("/{conversation_id}", response_model=ApiResponse[dict[str, bool]])
async def delete_conversation(
    request: Request,
    conversation_id: UUID,
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[dict[str, bool]]:
    await chat_service.delete_conversation(claims.user_id, conversation_id)
    return ApiResponse(request_id=get_request_id(request), data={"deleted": True})


@router.get("/{conversation_id}/messages", response_model=ApiResponse[MessageListData])
async def list_messages(
    request: Request,
    conversation_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[MessageListData]:
    items = await chat_service.list_messages(claims.user_id, conversation_id, limit=limit)
    return ApiResponse(
        request_id=get_request_id(request),
        data=MessageListData(items=items),
    )


@router.post("/{conversation_id}/messages", response_model=ApiResponse[MessageExchangeData])
async def post_message(
    request: Request,
    conversation_id: UUID,
    req: MessageCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    claims: AccessClaims = Depends(get_current_claims),
    chat_service: ChatService = Depends(get_chat_service),
) -> ApiResponse[MessageExchangeData]:
    if not idempotency_key:
        raise JarvisError(
            ErrorCode.VALIDATION_ERROR,
            "Idempotency-Key header (UUID) is required.",
        )
    try:
        UUID(idempotency_key)
    except ValueError as exc:
        raise JarvisError(
            ErrorCode.VALIDATION_ERROR,
            "Idempotency-Key header must be a valid UUID.",
        ) from exc

    exchange = await chat_service.send_message_rest(
        user_id=claims.user_id,
        conversation_id=conversation_id,
        idempotency_key=idempotency_key,
        req=req,
    )
    return ApiResponse(request_id=get_request_id(request), data=exchange)
