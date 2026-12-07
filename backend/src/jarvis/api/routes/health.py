"""Public health and readiness routes (DEPLOYMENT.md section 4, API_SPECIFICATION section 0)."""

from __future__ import annotations

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import text

from jarvis.api.dependencies import get_request_id
from jarvis.errors import ErrorCode
from jarvis.schemas import ApiResponse, ErrorBody

router = APIRouter(tags=["health"])


@router.get("/healthz", response_model=ApiResponse[dict[str, str]])
async def healthz(request: Request) -> ApiResponse[dict[str, str]]:
    return ApiResponse(request_id=get_request_id(request), data={"status": "ok"})


@router.get("/readyz", response_model=ApiResponse[dict[str, str]])
async def readyz(request: Request) -> JSONResponse:
    req_id = get_request_id(request)
    db_ok = False
    redis_ok = True

    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is not None:
        try:
            await redis_client.ping()
        except RedisError:
            redis_ok = False

    if not db_ok or not redis_ok:
        payload = ApiResponse[None](
            request_id=req_id,
            data=None,
            error=ErrorBody(
                code=ErrorCode.INTERNAL_ERROR,
                message="Service dependencies are not ready.",
                retryable=True,
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )

    ok_payload: ApiResponse[dict[str, str]] = ApiResponse(
        request_id=req_id,
        data={"status": "ready", "database": "ok", "redis": "ok"},
    )
    return JSONResponse(status_code=200, content=ok_payload.model_dump(mode="json"))
