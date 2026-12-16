from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import aliased

from backend.errors import ApiError
from backend.models import FeedHead, MetricEvent, Sample
from backend.read_api import Database, to_sample
from backend.security import CurrentIdentity, require_roles
from contracts.v1.models import Error, Event, Feed


router = APIRouter(prefix="/api/v1", tags=["alerting"])
require_worker = require_roles("worker")
EVENT_ERRORS = {
    401: {"model": Error, "description": "Токен отсутствует или неизвестен"},
    403: {"model": Error, "description": "Нет прав"},
    409: {"model": Error, "description": "Конфликт данных или курсора"},
    422: {"model": Error, "description": "Ошибка валидации"},
}


@router.get(
    "/events",
    operation_id="readEvents",
    responses=EVENT_ERRORS,
    summary="Замеры в порядке фиксации после курсора",
)
def read_events(
    identity: CurrentIdentity,
    db: Database,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Feed:
    require_worker(identity)
    last_sequence = db.scalar(select(FeedHead.last_sequence).where(FeedHead.id == 1))
    if last_sequence is None:
        last_sequence = 0
    if after > last_sequence:
        raise ApiError(409, "cursor_ahead", "Курсор опережает ленту")
    if after == last_sequence:
        return Feed(items=[], next_cursor=after)

    page = (
        select(MetricEvent)
        .where(MetricEvent.sequence > after, MetricEvent.sequence <= last_sequence)
        .order_by(MetricEvent.sequence)
        .limit(limit)
        .subquery()
    )
    event_row = aliased(MetricEvent, page)
    query = select(event_row, Sample).join_from(event_row, Sample).order_by(event_row.sequence)
    items = []
    next_cursor = after
    for event, sample in db.execute(query):
        items.append(Event(
            sequence=event.sequence, source_id=event.source_id, sample=to_sample(sample)
        ))
        next_cursor = event.sequence
    return Feed(items=items, next_cursor=next_cursor)
