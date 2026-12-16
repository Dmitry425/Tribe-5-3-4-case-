import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from backend.database import get_database_url, get_engine
from backend.errors import (
    ApiError,
    api_error_handler,
    http_error_handler,
    internal_error_handler,
    validation_error_handler,
)
from backend.event_api import router as event_router
from backend.netdoc_api import router as netdoc_router
from backend.read_api import router as read_router
from backend.readiness import router as readiness_router
from backend.request_limits import RequestLimitMiddleware
from backend.security import SERVICE_TOKEN_NAMES, token_hashes_from_env
from backend.source_api import router as source_router
from backend.write_api import router as write_router
from contracts.v1.models import Health


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    get_database_url()
    token_hashes_from_env(*SERVICE_TOKEN_NAMES)
    try:
        yield
    finally:
        if get_engine.cache_info().currsize:
            get_engine().dispose()
            get_engine.cache_clear()


app = FastAPI(
    title="ZUNAMI · мониторинг",
    version="1.0.0",
    description=(
        "Контракт кейса №4. Время UTC. В учебном моке данные живут до перезапуска процесса. "
        "Примеры, права и правила повторов описаны в contracts/v1/README.md."
    ),
    lifespan=lifespan,
)
app.add_middleware(RequestLimitMiddleware)
origins = [value.strip() for value in os.getenv("CORS_ORIGINS", "").split(",") if value.strip()]
if "*" in origins:
    raise ValueError("CORS_ORIGINS должен содержать явные адреса фронтенда")
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )
app.add_exception_handler(HTTPException, http_error_handler)
app.add_exception_handler(Exception, internal_error_handler)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(read_router)
app.include_router(event_router)
app.include_router(netdoc_router)
app.include_router(readiness_router)
app.include_router(source_router)
app.include_router(write_router)


@app.get("/healthz", tags=["health"], operation_id="health", summary="Health")
def get_healthz() -> Health:
    return Health(status="ok")
