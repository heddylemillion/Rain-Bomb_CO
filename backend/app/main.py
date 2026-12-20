from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles

from app.api import health
from app.api.v1 import admin, alerts, areas, chat, push, reports, risk, status
from app.core.config import get_settings
from app.core.errors import RequestContextMiddleware
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    yield


def _operation_id(route: APIRoute) -> str:
    """Use the route function's name (get_risk, list_areas, ...) as the OpenAPI operationId,
    so the generated frontend types have readable operation names."""
    return route.name


app = FastAPI(
    title="Rain Burst Early Warning API",
    version="0.1.0",
    description="Flood risk from rain bombs, per tambon. Every risk number comes from the "
    "Risk Engine and carries computed_at, is_simulated and is_stale.",
    lifespan=lifespan,
    generate_unique_id_function=_operation_id,
)
app.add_middleware(RequestContextMiddleware)
app.include_router(health.router)
app.include_router(areas.router)
app.include_router(risk.router)
app.include_router(alerts.router)
app.include_router(push.router)
app.include_router(status.router)
app.include_router(chat.router)
app.include_router(reports.router)
app.include_router(admin.router)
upload_dir = Path(get_settings().report_upload_dir)
upload_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=upload_dir), name="uploads")
