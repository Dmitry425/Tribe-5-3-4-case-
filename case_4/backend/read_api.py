from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, select, true
from sqlalchemy.orm import Session, aliased

from backend.database import get_db
from backend.errors import ApiError
from backend.models import Object, Sample as StoredSample, Source
from contracts.v1.models import (
    Error,
    HistoryPage,
    InfraObject,
    Inventory,
    Latest,
    ObjectId,
    Sample,
    UtcTime,
)
from contracts.v1.read_metrics import build_latest, valid_history_window


router = APIRouter(
    prefix="/api/v1/objects",
    tags=["dashboard"],
)
Database = Annotated[Session, Depends(get_db)]
METRIC_ERRORS = {
    404: {"model": Error, "description": "Ресурс отсутствует"},
    422: {"model": Error, "description": "Ошибка валидации"},
}


@router.get("", operation_id="listObjects", summary="Иерархия объектов плоским списком")
def objects(db: Database) -> Inventory:
    owner_vm_id = case(
        (Object.kind == "vm", Object.id),
        (Object.kind == "container", Object.parent_id),
    )
    query = select(
        Object.id, Object.parent_id, Object.kind, Object.name, Source.id.label("source_id")
    ).outerjoin(Source, Source.vm_id == owner_vm_id)
    items = [InfraObject(**row) for row in db.execute(query).mappings()]
    items.sort(key=lambda item: item.id)
    return Inventory(items=items)


def measured_object(db: Session, object_id: str) -> Object:
    obj = db.get(Object, object_id)
    if obj is None:
        raise ApiError(404, "object_unknown", "Объект отсутствует в каталоге")
    if obj.kind not in ("vm", "container"):
        raise ApiError(422, "not_measurable", "Замеры доступны для ВМ и контейнера")
    return obj


def to_sample(row: StoredSample) -> Sample:
    observed_at = row.observed_at
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    return Sample(
        object_id=row.object_id,
        observed_at=observed_at.astimezone(timezone.utc),
        runtime_state=row.runtime_state,
        cpu_pct=row.cpu_pct,
        memory_used_bytes=row.memory_used_bytes,
    )


@router.get(
    "/{object_id}/latest",
    operation_id="getLatest",
    responses=METRIC_ERRORS,
    summary="Последний замер и состояние объекта",
)
def latest(object_id: ObjectId, db: Database) -> Latest:
    obj = measured_object(db, object_id)
    vm_id = obj.id if obj.kind == "vm" else obj.parent_id
    newest = (
        select(StoredSample)
        .where(StoredSample.object_id == object_id)
        .order_by(StoredSample.observed_at.desc())
        .limit(1)
        .subquery()
    )
    sample_row = aliased(StoredSample, newest)
    query = (
        select(Source.interval_seconds, sample_row)
        .select_from(Source)
        .outerjoin(sample_row, true())
        .where(Source.vm_id == vm_id)
    )
    result = db.execute(query).one_or_none()
    if result is None:
        raise ApiError(404, "source_unknown", "Источник отсутствует в каталоге")
    interval_seconds, row = result
    sample = to_sample(row) if row is not None else None
    now = datetime.now(timezone.utc)
    return build_latest(object_id, interval_seconds, sample, now)


@router.get(
    "/{object_id}/history",
    operation_id="getHistory",
    responses=METRIC_ERRORS,
    summary="История за окно UTC [start, end)",
)
def history(
    object_id: ObjectId,
    db: Database,
    start: UtcTime,
    end: UtcTime,
    after: UtcTime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> HistoryPage:
    if not valid_history_window(start, end):
        raise ApiError(422, "invalid_range", "Окно должно быть больше нуля и до 31 суток")
    measured_object(db, object_id)

    query = select(StoredSample).where(
        StoredSample.object_id == object_id,
        StoredSample.observed_at >= start,
        StoredSample.observed_at < end,
    )
    if after is not None:
        query = query.where(StoredSample.observed_at > after)

    query = query.order_by(StoredSample.observed_at.asc()).limit(limit + 1)
    rows = db.scalars(query).all()
    items = [to_sample(row) for row in rows[:limit]]
    next_after = None
    if len(rows) > limit:
        next_after = items[-1].observed_at
    return HistoryPage(items=items, next_after=next_after)
