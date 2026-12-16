from fastapi import APIRouter
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from backend.errors import ApiError
from backend.models import Object, Source
from backend.read_api import Database
from backend.security import (
    BearerToken,
    CurrentIdentity,
    require_roles,
    require_settings_reader,
    require_source_owner,
    verify_locked_token,
)
from contracts.v1.models import (
    ContainerInput,
    Error,
    InfraObject,
    IntervalInput,
    ObjectId,
    Settings,
)


router = APIRouter(prefix="/api/v1/sources")
require_operator = require_roles("operator")
SOURCE_ERRORS = {
    401: {"model": Error, "description": "Токен отсутствует или неизвестен"},
    403: {"model": Error, "description": "Нет прав"},
    404: {"model": Error, "description": "Ресурс отсутствует"},
    422: {"model": Error, "description": "Ошибка валидации"},
}


@router.put(
    "/{source_id}/containers/{object_id}",
    tags=["inventory"],
    operation_id="registerContainer",
    responses=SOURCE_ERRORS,
    summary="Создать контейнер источника или обновить его имя",
)
def register_container(
    source_id: ObjectId,
    object_id: ObjectId,
    body: ContainerInput,
    token: BearerToken,
    identity: CurrentIdentity,
    db: Database,
) -> InfraObject:
    require_source_owner(source_id, identity)
    vm_query = (
        select(Object, Source.credential_hash)
        .join(Source, Source.vm_id == Object.id)
        .where(Source.id == source_id)
        .with_for_update(read=True)
    )
    result = db.execute(vm_query).one_or_none()
    if result is None:
        raise ApiError(404, "source_unknown", "Источник отсутствует в каталоге")
    vm, credential_hash = result
    verify_locked_token(token, credential_hash)
    if vm.kind != "vm":
        raise ApiError(422, "validation_error", "Источник должен быть привязан к ВМ")

    vm_id = vm.id
    prefix = f"{vm_id}."
    if not object_id.startswith(prefix) or object_id == prefix:
        raise ApiError(422, "invalid_container_id", "Ожидается <vm_id>.<логическое_имя>")
    if "\x00" in body.name:
        details = [{"field": "body.name", "message": "Нулевой символ недопустим"}]
        raise ApiError(
            422, "validation_error", "Проверьте поля запроса", details
        )

    statement = insert(Object).values(
        id=object_id, parent_id=vm_id, kind="container", name=body.name
    )
    statement = statement.on_conflict_do_update(
        index_elements=[Object.id],
        set_={"name": statement.excluded.name},
        where=(Object.kind == "container") & (Object.parent_id == vm_id),
    ).returning(Object.id)
    if db.scalar(statement) is None:
        raise ApiError(403, "object_forbidden", "ID уже занят другим объектом")

    db.commit()
    return InfraObject(
        id=object_id,
        parent_id=vm_id,
        kind="container",
        name=body.name,
        source_id=source_id,
    )


@router.get(
    "/{source_id}/settings",
    tags=["settings"],
    operation_id="getSettings",
    responses=SOURCE_ERRORS,
    summary="Текущий интервал сбора источника",
)
def get_settings(
    source_id: ObjectId,
    identity: CurrentIdentity,
    db: Database,
) -> Settings:
    require_settings_reader(source_id, identity)
    query = select(Source.interval_seconds).where(Source.id == source_id)
    interval_seconds = db.scalar(query)
    if interval_seconds is None:
        raise ApiError(404, "source_unknown", "Источник отсутствует в каталоге")
    return Settings(source_id=source_id, interval_seconds=interval_seconds)


@router.put(
    "/{source_id}/settings",
    tags=["settings"],
    operation_id="setSettings",
    responses=SOURCE_ERRORS,
    summary="Сохранить интервал сбора в секундах",
)
def set_settings(
    source_id: ObjectId,
    body: IntervalInput,
    identity: CurrentIdentity,
    db: Database,
) -> Settings:
    require_operator(identity)
    statement = (
        update(Source)
        .where(Source.id == source_id)
        .values(interval_seconds=body.interval_seconds)
        .returning(Source.interval_seconds)
    )
    interval_seconds = db.scalar(statement)
    if interval_seconds is None:
        raise ApiError(404, "source_unknown", "Источник отсутствует в каталоге")
    db.commit()
    return Settings(source_id=source_id, interval_seconds=interval_seconds)
