"""FastAPI entry point for taskboard37-api."""

from __future__ import annotations

import asyncio
import os
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__
from .db import StorageUnavailable
from .logging_config import configure_logging
from .metrics import MetricsMiddleware
from .tasks import TaskStore, get_task_store
from .tasks import router as tasks_router
from .tracing import configure_tracing, tracing_enabled

configure_logging(level=os.environ.get("LOG_LEVEL", "INFO"))
if tracing_enabled():
    configure_tracing()

app = FastAPI(title="taskboard37-api", version=__version__)
app.add_middleware(MetricsMiddleware)
app.include_router(tasks_router)
if tracing_enabled():
    FastAPIInstrumentor.instrument_app(app)


class HealthResponse(BaseModel):
    status: str


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe — returns 200 as long as the process is responding."""
    return HealthResponse(status="ok")


@app.get("/ready", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
async def ready(
    store: Annotated[TaskStore, Depends(get_task_store)],
) -> HealthResponse | JSONResponse:
    """Readiness probe — 200 when the database answers within 1 s, else 503."""
    try:
        await asyncio.wait_for(asyncio.to_thread(store.ping), timeout=1.0)
    except (StorageUnavailable, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return HealthResponse(status="ready")


@app.get("/ping")
def ping() -> dict[str, str]:
    """Simple ping endpoint."""
    return {"pong": "taskboard37-api"}


@app.get("/metrics")
def metrics() -> Response:
    """Prometheus scrape endpoint."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
