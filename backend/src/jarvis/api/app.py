"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from jarvis.ai.providers import AIProvider, build_ai_provider
from jarvis.api.middleware import register_middleware_and_handlers
from jarvis.api.routes import (
    activity,
    approvals,
    auth,
    conversations,
    devices,
    emergency_stop,
    health,
    me,
    tasks,
    tools,
    usage,
    ws,
    ws_bridge,
)
from jarvis.api.routes import (
    settings as settings_routes,
)
from jarvis.bridge_gateway.hub import BridgeHub
from jarvis.bridge_gateway.pairing import PairingService
from jarvis.config import Settings, get_settings
from jarvis.database.session import create_db_engine, create_session_factory
from jarvis.monitoring.logging import configure_logging
from jarvis.monitoring.otel import configure_otel
from jarvis.monitoring.rate_limit import RateLimiter
from jarvis.orchestrator.auth_service import AuthService
from jarvis.orchestrator.chat_service import ChatService, WsEventBuffer
from jarvis.orchestrator.planner import TaskPlanner
from jarvis.orchestrator.task_service import TaskService
from jarvis.security.envelopes import ServerKeyset
from jarvis.security.oidc import OIDCProvider, build_oidc_provider
from jarvis.security.step_up import StepUpProvider, StepUpTokenService, build_step_up_provider
from jarvis.security.tokens import WsTicketStore
from jarvis.tools.registry import ToolRegistry


def create_app(
    *,
    settings: Settings | None = None,
    engine: AsyncEngine | None = None,
    ai_provider: AIProvider | None = None,
    oidc_provider: OIDCProvider | None = None,
    step_up_provider: StepUpProvider | None = None,
    server_keyset: ServerKeyset | None = None,
    redis_client: Redis | None = None,
    enable_redis: bool = True,
) -> FastAPI:
    cfg = settings or get_settings()
    cfg.resolve_jwt_secret()
    configure_logging(cfg.log_level)
    configure_otel(otlp_endpoint=cfg.otel_exporter_otlp_endpoint)

    db_engine = engine or create_db_engine(cfg)
    session_factory = create_session_factory(db_engine)
    redis_conn: Redis | None = redis_client
    if redis_conn is None and enable_redis and cfg.redis_url:
        redis_conn = Redis.from_url(cfg.redis_url, decode_responses=True)

    resolved_oidc = oidc_provider or build_oidc_provider(cfg)
    resolved_ai = ai_provider or build_ai_provider(cfg)
    resolved_step_up = step_up_provider or build_step_up_provider(cfg)
    resolved_keyset = server_keyset or ServerKeyset.from_settings(cfg)
    tool_registry = ToolRegistry()
    planner = TaskPlanner(ai_provider=resolved_ai, registry=tool_registry)
    bridge_hub = BridgeHub(settings=cfg, redis=redis_conn)
    ticket_store = WsTicketStore(ttl_seconds=cfg.ws_ticket_ttl_seconds, redis=redis_conn)
    event_buffer = WsEventBuffer(redis=redis_conn)
    rate_limiter = RateLimiter(
        limit=cfg.rate_limit_requests_per_minute,
        window_seconds=60,
        redis=redis_conn,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if engine is None:
            await db_engine.dispose()
        if redis_client is None and redis_conn is not None:
            await redis_conn.aclose()

    app = FastAPI(title="JARVIS API", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.engine = db_engine
    app.state.session_factory = session_factory
    app.state.redis = redis_conn
    app.state.rate_limiter = rate_limiter
    app.state.auth_service = AuthService(
        settings=cfg,
        session_factory=session_factory,
        oidc_provider=resolved_oidc,
        ws_ticket_store=ticket_store,
    )
    app.state.chat_service = ChatService(
        settings=cfg,
        session_factory=session_factory,
        ai_provider=resolved_ai,
        event_buffer=event_buffer,
    )
    app.state.step_up_service = StepUpTokenService(settings=cfg, provider=resolved_step_up)
    app.state.pairing_service = PairingService(
        session_factory=session_factory,
        server_keyset=resolved_keyset,
    )
    app.state.bridge_hub = bridge_hub
    app.state.tool_registry = tool_registry
    app.state.server_keyset = resolved_keyset
    app.state.task_service = TaskService(
        settings=cfg,
        session_factory=session_factory,
        planner=planner,
        registry=tool_registry,
        server_keyset=resolved_keyset,
        bridge_hub=bridge_hub,
        event_buffer=event_buffer,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Request-ID",
            "X-Step-Up-Token",
        ],
    )
    register_middleware_and_handlers(app)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(devices.router)
    app.include_router(conversations.router)
    app.include_router(settings_routes.router)
    app.include_router(usage.router)
    app.include_router(activity.router)
    app.include_router(tasks.router)
    app.include_router(approvals.router)
    app.include_router(emergency_stop.router)
    app.include_router(tools.router)
    app.include_router(ws.router)
    app.include_router(ws_bridge.router)

    return app
