from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import FeedHead, MetricEvent, Source
from backend.security import (
    SERVICE_TOKEN_NAMES, source_with_service_token, token_hashes_from_env,
)


router = APIRouter(include_in_schema=False)


def not_ready(reason: str) -> JSONResponse:
    return JSONResponse(status_code=503, content={"status": "not_ready", "reason": reason})


@router.get("/readyz")
def get_readiness(db: Annotated[Session, Depends(get_db)]) -> JSONResponse:
    try:
        service_hashes = token_hashes_from_env(*SERVICE_TOKEN_NAMES)
    except ValueError:
        return not_ready("invalid_service_tokens")

    newest_event = select(func.max(MetricEvent.sequence)).scalar_subquery()
    query = select(FeedHead.last_sequence, newest_event).where(FeedHead.id == 1)
    try:
        feed = db.execute(query).one_or_none()
        if feed is None:
            return not_ready("feed_head_missing")
        last_sequence, newest_sequence = feed
        if newest_sequence is not None and last_sequence < newest_sequence:
            return not_ready("feed_head_behind")
        if db.scalar(select(Source.id).limit(1)) is None:
            return not_ready("sources_missing")
        if source_with_service_token(db, service_hashes.values()) is not None:
            return not_ready("service_token_conflict")
    except SQLAlchemyError:
        return not_ready("database_unavailable")

    return JSONResponse(content={"status": "ok"})
