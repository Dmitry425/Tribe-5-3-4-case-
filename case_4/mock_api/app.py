"""Executable reference for v1. Run one worker because the mock uses memory."""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from contracts.v1.models import (
    Batch, ContainerInput, Error, Feed, Health, HistoryPage, InfraObject, IntervalInput,
    Inventory, Latest, ObjectId, Receipt, Settings, Topology, UtcTime,
)
from mock_api.store import ApiError, EXAMPLES, SOURCE_VMS, Store


# Public demonstration credentials, valid only for this disposable mock.
TOKENS = {"demo-a": "agent-a", "demo-b": "agent-b", "demo-sim": "sim",
          "demo-alerts": "worker", "demo-admin": "operator"}
bearer = HTTPBearer(auto_error=False, scheme_name="Bearer")


def identify(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    identity = TOKENS.get(auth.credentials) if auth else None
    if not identity:
        raise ApiError(401, "unauthorized", "Требуется действующий Bearer-токен")
    return identity


Identity = Annotated[str, Depends(identify)]
Size = Annotated[int, Query(ge=1, le=500)]
BatchBody = Annotated[Batch, Body(openapi_examples={"sim": {
    "summary": "Две исторические точки. Для отправки выберите токен demo-sim.",
    "value": json.loads((EXAMPLES / "batch.json").read_text(encoding="utf-8")),
}})]


def require(identity, *allowed):
    if identity not in allowed:
        raise ApiError(403, "forbidden", "Недостаточно прав для операции")


def require_source(source_id):
    if source_id not in SOURCE_VMS:
        raise ApiError(404, "source_unknown", "Источник отсутствует в каталоге")


def errors(*codes):
    descriptions = {401: "Токен отсутствует или неизвестен", 403: "Нет прав", 404: "Ресурс отсутствует",
                    409: "Конфликт данных или курсора", 422: "Ошибка валидации"}
    return {code: {"model": Error, "description": descriptions[code]} for code in codes}


def utc_now():
    return datetime.now(timezone.utc)


def create_app(clock=utc_now):
    app = FastAPI(title="ZUNAMI · мониторинг", version="1.0.0", description=(
        "Контракт кейса №4. Время UTC. В учебном моке данные живут до перезапуска процесса. "
        "Примеры, права и правила повторов описаны в contracts/v1/README.md."
    ))
    app.add_middleware(CORSMiddleware,
                       allow_origins=os.getenv("MOCK_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,"
                                              "http://localhost:5500,http://127.0.0.1:5500").split(","),
                       allow_methods=["GET", "POST", "PUT", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type"])
    store = Store(clock())

    @app.exception_handler(ApiError)
    async def api_error(_request, exc):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(status_code=exc.status, headers=headers,
                            content={"code": exc.code, "message": exc.message, "details": []})

    @app.exception_handler(RequestValidationError)
    async def bad_input(_request, exc):
        details = [{"field": ".".join(str(part) for part in err["loc"]), "message": err["msg"]}
                   for err in exc.errors()]
        return JSONResponse(status_code=422, content={
            "code": "validation_error", "message": "Проверьте поля запроса", "details": details})

    @app.get("/healthz", tags=["health"], operation_id="health")
    def health() -> Health:
        return Health(status="ok")

    @app.get("/api/v1/objects", tags=["dashboard"], operation_id="listObjects",
             summary="Иерархия объектов плоским списком")
    def objects() -> Inventory:
        with store.lock:
            return Inventory(items=sorted(store.objects.values(), key=lambda o: o.id))

    @app.put("/api/v1/sources/{source_id}/containers/{object_id}", tags=["inventory"],
             operation_id="registerContainer", responses=errors(401, 403, 404, 422),
             summary="Создать контейнер источника или обновить его имя")
    def register(source_id: ObjectId, object_id: ObjectId, body: ContainerInput, identity: Identity) -> InfraObject:
        require(identity, source_id)
        require_source(source_id)
        vm = SOURCE_VMS[source_id]
        if not object_id.startswith(vm + ".") or object_id == vm + ".":
            raise ApiError(422, "invalid_container_id", "Ожидается <vm_id>.<логическое_имя>")
        with store.lock:
            return store.add(object_id, vm, "container", body.name, source_id)

    @app.post("/api/v1/metrics/batches", tags=["ingest"], operation_id="ingestBatch",
              summary="Атомарно принять от 1 до 500 замеров", responses=errors(401, 403, 404, 409, 422))
    def ingest(body: BatchBody, identity: Identity) -> Receipt:
        require(identity, body.source_id)
        require_source(body.source_id)
        with store.lock:
            return store.ingest(body, clock())

    @app.get("/api/v1/objects/{object_id}/latest", tags=["dashboard"], operation_id="getLatest",
             responses=errors(404, 422), summary="Последний замер и состояние объекта")
    def latest(object_id: ObjectId) -> Latest:
        with store.lock:
            return store.latest(object_id, clock())

    @app.get("/api/v1/objects/{object_id}/history", tags=["dashboard"], operation_id="getHistory",
             responses=errors(404, 422), summary="История за окно UTC [start, end)")
    def history(object_id: ObjectId, start: UtcTime, end: UtcTime, after: UtcTime | None = None,
                limit: Size = 200) -> HistoryPage:
        if not start < end or end - start > timedelta(days=31):
            raise ApiError(422, "invalid_range", "Окно должно быть больше нуля и до 31 суток")
        with store.lock:
            store.measured_object(object_id)
            series = store.series.get(object_id, {})
            keys = sorted(t for t in series if start <= t < end and (after is None or t > after))
            items = [series[t] for t in keys[:limit]]
            return HistoryPage(items=items, next_after=items[-1].observed_at if len(keys) > limit else None)

    @app.get("/api/v1/events", tags=["alerting"], operation_id="readEvents", responses=errors(401, 403, 409, 422),
             summary="Замеры в порядке фиксации после курсора")
    def events(identity: Identity, after: Annotated[int, Query(ge=0)] = 0, limit: Size = 100) -> Feed:
        require(identity, "worker")
        with store.lock:
            if after > len(store.events):
                raise ApiError(409, "cursor_ahead", "Курсор опережает ленту")
            page = store.events[after:after + limit]
            return Feed(items=page, next_cursor=page[-1].sequence if page else after)

    @app.get("/api/v1/sources/{source_id}/settings", tags=["settings"], operation_id="getSettings",
             summary="Текущий интервал сбора источника", responses=errors(401, 403, 404, 422))
    def settings(source_id: ObjectId, identity: Identity) -> Settings:
        require(identity, source_id, "operator")
        require_source(source_id)
        with store.lock:
            return Settings(source_id=source_id, interval_seconds=store.intervals[source_id])

    @app.put("/api/v1/sources/{source_id}/settings", tags=["settings"], operation_id="setSettings",
             summary="Сохранить интервал сбора в секундах", responses=errors(401, 403, 404, 422))
    def update_settings(source_id: ObjectId, body: IntervalInput, identity: Identity) -> Settings:
        require(identity, "operator")
        require_source(source_id)
        with store.lock:
            store.intervals[source_id] = body.interval_seconds
            return Settings(source_id=source_id, interval_seconds=body.interval_seconds)

    @app.get("/api/v1/integrations/netdoc/topology", tags=["netdoc"], operation_id="exportTopology",
             summary="Скачать входной JSON для загрузчика кейса №3")
    def topology() -> Topology:
        return store.topology

    return app


app = create_app()
