import os
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from hashlib import sha256
from hmac import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.errors import ApiError
from backend.models import Source
from contracts.v1.models import Batch, ObjectId

Role = Literal["agent", "worker", "operator"]
SERVICE_TOKEN_NAMES = ("WORKER_TOKEN", "OPERATOR_TOKEN")
bearer = HTTPBearer(auto_error=False, scheme_name="Bearer")


@dataclass(frozen=True)
class Identity:
    role: Role
    source_id: str | None = None


def hash_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def valid_token(token: str | None) -> bool:
    return bool(token and not any(char.isspace() for char in token))


def validate_token(tokens: Sequence[str | None]) -> None:
    if not all(valid_token(token) for token in tokens):
        raise ValueError("Токены должны быть непустыми и без пробельных символов")
    if len(set(tokens)) != len(tokens):
        raise ValueError("Токены должны быть различны")


def token_hashes_from_env(*names: str) -> dict[str, str]:
    tokens = {name: os.getenv(name, "") for name in names}
    try:
        validate_token(list(tokens.values()))
    except ValueError as exc:
        raise ValueError(f"{', '.join(names)}: {exc}") from None
    return {name: hash_token(token) for name, token in tokens.items()}


def source_with_service_token(
    session: Session, service_hashes: Collection[str]
) -> str | None:
    return session.scalar(
        select(Source.id).where(Source.credential_hash.in_(service_hashes)).limit(1)
    )


def unauthorized() -> ApiError:
    return ApiError(401, "unauthorized", "Требуется действующий Bearer-токен")


def get_bearer_token(
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if len(request.headers.getlist("authorization")) != 1:
        raise unauthorized()
    if auth is None or not valid_token(auth.credentials):
        raise unauthorized()
    return auth.credentials


BearerToken = Annotated[str, Depends(get_bearer_token)]


def verify_locked_token(token: str, stored_hash: str) -> None:
    if not compare_digest(hash_token(token), stored_hash):
        raise unauthorized()


def get_identity(
    token: BearerToken,
    session: Annotated[Session, Depends(get_db)],
) -> Identity:
    service_hashes = token_hashes_from_env(*SERVICE_TOKEN_NAMES)
    digest = hash_token(token)
    source_id = session.scalars(select(Source.id).where(Source.credential_hash == digest)).one_or_none()
    worker = compare_digest(digest, service_hashes["WORKER_TOKEN"])
    operator = compare_digest(digest, service_hashes["OPERATOR_TOKEN"])
    if source_id is not None:
        if worker or operator:
            raise unauthorized()
        return Identity("agent", source_id)
    if worker:
        return Identity("worker")
    if operator:
        return Identity("operator")
    raise unauthorized()


CurrentIdentity = Annotated[Identity, Depends(get_identity)]


def forbidden() -> ApiError:
    return ApiError(403, "forbidden", "Недостаточно прав для операции")


def require_roles(*allowed: Role) -> Callable[[Identity], Identity]:
    def check(identity: CurrentIdentity) -> Identity:
        if identity.role not in allowed:
            raise forbidden()
        return identity

    return check


def require_source_owner(source_id: ObjectId, identity: CurrentIdentity) -> Identity:
    if identity.role != "agent" or identity.source_id != source_id:
        raise forbidden()
    return identity


def require_settings_reader(source_id: ObjectId, identity: CurrentIdentity) -> Identity:
    if identity.role == "operator":
        return identity
    return require_source_owner(source_id, identity)


def require_owned_batch(body: Batch, identity: CurrentIdentity) -> Batch:
    require_source_owner(body.source_id, identity)
    return body
