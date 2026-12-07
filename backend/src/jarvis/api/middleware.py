"""Request correlation ID, RateLimit headers, and safe error handling middleware."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from jarvis.errors import ErrorCode, JarvisError
from jarvis.monitoring.logging import device_id_var, get_logger, request_id_var, user_id_var
from jarvis.monitoring.rate_limit import RateLimitResult
from jarvis.schemas import ApiResponse, ErrorBody

logger = get_logger("jarvis.api")


def register_middleware_and_handlers(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or f"req_{uuid4().hex[:16]}"
        request.state.request_id = req_id
        tok_req = request_id_var.set(req_id)
        tok_user = user_id_var.set(None)
        tok_dev = device_id_var.set(None)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            rl: RateLimitResult | None = getattr(request.state, "rate_limit", None)
            if rl is not None:
                response.headers["RateLimit-Limit"] = str(rl.limit)
                response.headers["RateLimit-Remaining"] = str(rl.remaining)
                response.headers["RateLimit-Reset"] = str(rl.reset_seconds)
            logger.info(
                "HTTP request completed",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                    }
                },
            )
            return response
        finally:
            request_id_var.reset(tok_req)
            user_id_var.reset(tok_user)
            device_id_var.reset(tok_dev)

    @app.exception_handler(JarvisError)
    async def jarvis_error_handler(request: Request, exc: JarvisError) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", f"req_{uuid4().hex[:16]}"))
        payload = ApiResponse[None](
            request_id=req_id,
            data=None,
            error=ErrorBody(code=exc.code, message=exc.message, retryable=exc.retryable),
        )
        headers = {"X-Request-ID": req_id, **exc.headers}
        return JSONResponse(
            status_code=exc.http_status,
            content=payload.model_dump(mode="json"),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", f"req_{uuid4().hex[:16]}"))
        payload = ApiResponse[None](
            request_id=req_id,
            data=None,
            error=ErrorBody(
                code=ErrorCode.VALIDATION_ERROR,
                message="Request validation failed.",
                retryable=False,
            ),
        )
        return JSONResponse(
            status_code=422,
            content=payload.model_dump(mode="json"),
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = str(getattr(request.state, "request_id", f"req_{uuid4().hex[:16]}"))
        logger.error("Unhandled API exception", exc_info=exc)
        payload = ApiResponse[None](
            request_id=req_id,
            data=None,
            error=ErrorBody(
                code=ErrorCode.INTERNAL_ERROR,
                message="An unexpected internal error occurred.",
                retryable=True,
            ),
        )
        return JSONResponse(
            status_code=500,
            content=payload.model_dump(mode="json"),
            headers={"X-Request-ID": req_id},
        )
