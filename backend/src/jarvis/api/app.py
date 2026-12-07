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
    auth,
    conversations,
    devices,
    health,
    me,
    usage,
    ws,
)
from jarvis.api.routes import (
    settings as settings_routes,
)
from jarvis.config import Settings, get_settings
from jarvis.database.session import create_db_engine, create_session_factory
from jarvis.monitoring.logging import configure_logging
from jarvis.monitoring.otel import configure_otel
from jarvis.monitoring.rate_limit import RateLimiter
from jarvis.orchestrator.auth_service import AuthService
from jarvis.orchestrator.chat_service import ChatService, WsEventBuffer
from jarvis.security.oidc import OIDCProvider, build_oidc_provider
from jarvis.security.tokens import WsTicketStore


def create_app(
    *,
    settings: Settings | None = None,
    engine: AsyncEngine | None = None,
    ai_provider: AIProvider | None = None,
    oidc_provider: OIDCProvider | None = None,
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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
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
    app.include_router(ws.router)

    return app
