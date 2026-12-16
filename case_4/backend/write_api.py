import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, Depends
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.errors import ApiError
from backend.models import Batch as StoredBatch
from backend.models import FeedHead, MetricEvent, Object
from backend.models import Sample as StoredSample
from backend.models import Source
from backend.security import (
    BearerToken,
    CurrentIdentity,
    require_source_owner,
    verify_locked_token,
)
from contracts.v1.models import Batch, Error, Receipt


router = APIRouter(prefix="/api/v1/metrics", tags=["ingest"])
MAX_MEMORY_BYTES = 2**63 - 1
SAMPLE_CONFLICT_MESSAGE = "Для объекта уже есть замер с таким временем"
BATCH_EXAMPLE_PATH = (
    Path(__file__).resolve().parents[1] / "contracts" / "v1" / "examples" / "batch.json"
)
BATCH_EXAMPLES = {
    "sim": {
        "summary": "Две исторические точки. Для отправки выберите токен demo-sim.",
        "value": json.loads(BATCH_EXAMPLE_PATH.read_text(encoding="utf-8")),
    },
}
BATCH_ERRORS = {
    401: {"model": Error, "description": "Токен отсутствует или неизвестен"},
    403: {"model": Error, "description": "Нет прав"},
    404: {"model": Error, "description": "Ресурс отсутствует"},
    409: {"model": Error, "description": "Конфликт данных или курсора"},
    422: {"model": Error, "description": "Ошибка валидации"},
}


def batch_payload_hash(batch: Batch) -> str:
    payload = batch.model_dump(mode="json")
    for sample in payload["samples"]:
        if sample["cpu_pct"] == 0:
            sample["cpu_pct"] = 0.0
    canonical_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return sha256(canonical_json.encode("utf-8")).hexdigest()


def reserve_batch(db: Session, batch: Batch, payload_hash: str) -> bool:
    statement = (
        insert(StoredBatch)
        .values(
            source_id=batch.source_id,
            batch_id=batch.batch_id,
            payload_hash=payload_hash,
            sample_count=len(batch.samples),
        )
        .on_conflict_do_nothing(
            index_elements=[StoredBatch.source_id, StoredBatch.batch_id]
        )
        .returning(StoredBatch.batch_id)
    )
    if db.scalar(statement) is not None:
        return True

    previous_hash = db.execute(
        select(StoredBatch.payload_hash).where(
            StoredBatch.source_id == batch.source_id,
            StoredBatch.batch_id == batch.batch_id,
        )
    ).scalar_one()
    if previous_hash != payload_hash:
        raise ApiError(
            409, "batch_conflict", "Этот batch_id уже использован с другим содержимым"
        )
    return False


def validate_samples(db: Session, batch: Batch, vm_id: str) -> None:
    object_ids = {sample.object_id for sample in batch.samples}
    query = (
        select(Object)
        .where(Object.id.in_(object_ids))
        .order_by(Object.id)
        .with_for_update(read=True)
    )
    objects_by_id = {obj.id: obj for obj in db.scalars(query)}
    latest_allowed = datetime.now(timezone.utc) + timedelta(seconds=60)
    seen: set[tuple[str, datetime]] = set()

    for index, sample in enumerate(batch.samples):
        if sample.observed_at > latest_allowed:
            raise ApiError(
                422,
                "clock_ahead",
                "Часы источника опережают сервер более чем на 60 секунд",
            )

        obj = objects_by_id.get(sample.object_id)
        if obj is None:
            raise ApiError(404, "object_unknown", "Объект отсутствует в каталоге")
        if obj.kind not in ("vm", "container"):
            raise ApiError(422, "not_measurable", "Замеры доступны для ВМ и контейнера")
        owner_vm_id = obj.id if obj.kind == "vm" else obj.parent_id
        if owner_vm_id != vm_id:
            raise ApiError(
                403, "object_forbidden", "Объект принадлежит другому источнику"
            )

        key = (sample.object_id, sample.observed_at)
        if key in seen:
            raise ApiError(409, "sample_conflict", SAMPLE_CONFLICT_MESSAGE)
        seen.add(key)

        memory = sample.memory_used_bytes
        if memory is not None and memory > MAX_MEMORY_BYTES:
            details = [{
                "field": f"body.samples.{index}.memory_used_bytes",
                "message": f"Значение должно быть не больше {MAX_MEMORY_BYTES}",
            }]
            raise ApiError(422, "validation_error", "Проверьте поля запроса", details)


def store_samples(db: Session, batch: Batch) -> None:
    ordered_samples = sorted(
        batch.samples, key=lambda sample: (sample.object_id, sample.observed_at)
    )
    rows = []
    for sample in ordered_samples:
        rows.append({
            "batch_id": batch.batch_id,
            "source_id": batch.source_id,
            **sample.model_dump(),
        })

    statement = (
        insert(StoredSample)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=[StoredSample.object_id, StoredSample.observed_at]
        )
        .returning(StoredSample.object_id)
    )
    inserted = db.scalars(statement).all()
    if len(inserted) != len(rows):
        raise ApiError(409, "sample_conflict", SAMPLE_CONFLICT_MESSAGE)


def publish_events(db: Session, batch: Batch) -> None:
    query = select(FeedHead).where(FeedHead.id == 1).with_for_update()
    head = db.execute(query).scalar_one()
    sequence = head.last_sequence
    for sample in batch.samples:
        sequence += 1
        db.add(MetricEvent(
            sequence=sequence,
            source_id=batch.source_id,
            object_id=sample.object_id,
            observed_at=sample.observed_at,
        ))
    head.last_sequence = sequence


@router.post(
    "/batches",
    operation_id="ingestBatch",
    summary="Атомарно принять от 1 до 500 замеров",
    responses=BATCH_ERRORS,
)
def ingest(
    body: Annotated[Batch, Body(openapi_examples=BATCH_EXAMPLES)],
    identity: CurrentIdentity,
    token: BearerToken,
    db: Annotated[Session, Depends(get_db)],
) -> Receipt:
    require_source_owner(body.source_id, identity)
    source_query = (
        select(Source.vm_id, Source.credential_hash, Object.kind)
        .select_from(Source)
        .join(Object, Object.id == Source.vm_id)
        .where(Source.id == body.source_id)
        .with_for_update(read=True)
    )
    result = db.execute(source_query).one_or_none()
    if result is None:
        raise ApiError(404, "source_unknown", "Источник отсутствует в каталоге")

    vm_id, credential_hash, kind = result
    verify_locked_token(token, credential_hash)
    if kind != "vm":
        raise ApiError(422, "validation_error", "Источник должен быть привязан к ВМ")

    payload_hash = batch_payload_hash(body)
    if not reserve_batch(db, body, payload_hash):
        return Receipt(batch_id=body.batch_id, result="duplicate", inserted_samples=0)

    validate_samples(db, body, vm_id)
    store_samples(db, body)
    publish_events(db, body)
    db.commit()
    return Receipt(
        batch_id=body.batch_id, result="accepted", inserted_samples=len(body.samples)
    )
