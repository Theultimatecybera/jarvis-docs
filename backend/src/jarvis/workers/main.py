"""Background worker entrypoint for docker-compose stack (Phase 1 heartbeat skeleton)."""

from __future__ import annotations

import asyncio
import contextlib
import signal

from sqlalchemy import text

from jarvis.config import get_settings
from jarvis.database.session import create_db_engine
from jarvis.monitoring.logging import configure_logging, get_logger
from jarvis.monitoring.otel import configure_otel

logger = get_logger("jarvis.workers")


async def run_worker_loop(stop_event: asyncio.Event | None = None) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    configure_otel(
        service_name="jarvis-worker",
        otlp_endpoint=settings.otel_exporter_otlp_endpoint,
    )
    engine = create_db_engine(settings)
    stopper = stop_event or asyncio.Event()

    logger.info("Worker process started")
    try:
        while not stopper.is_set():
            try:
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
            except Exception as exc:
                logger.warning(
                    "Worker DB connectivity check failed",
                    extra={"extra_fields": {"error": str(exc)}},
                )
            try:
                await asyncio.wait_for(stopper.wait(), timeout=30.0)
            except TimeoutError:
                continue
    finally:
        await engine.dispose()
        logger.info("Worker process stopped")


def main() -> None:
    stop_event = asyncio.Event()
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)
    try:
        loop.run_until_complete(run_worker_loop(stop_event))
    finally:
        loop.close()


if __name__ == "__main__":
    main()
