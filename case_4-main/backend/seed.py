from hmac import compare_digest

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Object, Source
from backend.security import (
    SERVICE_TOKEN_NAMES, source_with_service_token, token_hashes_from_env,
)


def validate_object(session: Session, obj: Object) -> None:
    allowed_parents = {
        "datacenter": None,
        "rack": "datacenter",
        "server": "rack",
        "vm": "server",
        "container": "vm",
    }

    if obj.kind not in allowed_parents:
        raise ValueError(f"Такого типа объекта {obj.id} не существует")
    expected_kind = allowed_parents[obj.kind]

    if obj.parent_id is None and obj.kind == "datacenter":
        return
    elif obj.parent_id is None:
        raise ValueError(f"Для объекта {obj.id} родитель должен существовать")

    parent = session.get(Object, obj.parent_id)

    if parent is None:
        raise ValueError(f"{obj.parent_id}  родитель не найден")

    parent_kind = parent.kind

    if parent_kind != expected_kind:
        raise ValueError(
            f"Для объекта {obj.id} ожидается родитель "
            f"типа {expected_kind}, получен {parent_kind}"
        )


def validate_source(session: Session, source: Source) -> None:
    obj = session.get(Object, source.vm_id)
    if obj is None:
        raise ValueError(f"По {source.vm_id} не существует данных")
    if obj.kind != "vm":
        raise ValueError(f"тип {obj.kind} не vm")


INITIAL_OBJECTS = (
    ("dc-a", "datacenter", None, "ЦОД A"),
    ("dc-b", "datacenter", None, "ЦОД B"),
    ("rack-a", "rack", "dc-a", "Стойка A"),
    ("rack-b", "rack", "dc-b", "Стойка B"),
    ("host-a", "server", "rack-a", "Сервер A"),
    ("host-b", "server", "rack-b", "Сервер B"),
    ("vm-a", "vm", "host-a", "zunami-vm-a"),
    ("vm-b", "vm", "host-b", "zunami-vm-b"),
    ("vm-sim", "vm", "host-a", "VM SIM"),
    ("vm-sim.api", "container", "vm-sim", "Сценарий CPU"),
    ("vm-sim.empty", "container", "vm-sim", "Без замеров"),
    ("vm-sim.stale", "container", "vm-sim", "Источник молчит"),
    ("vm-sim.stopped", "container", "vm-sim", "Остановлен"),
)


def ensure_objects(session: Session) -> None:
    for object_id, kind, parent_id, name in INITIAL_OBJECTS:
        obj = session.get(Object, object_id)
        if obj is None:
            obj = Object(id=object_id, kind=kind, parent_id=parent_id, name=name)
            validate_object(session, obj)
            session.add(obj)
            session.flush()
            continue

        if obj.kind != kind:
            raise ValueError(f"{object_id}: ожидается тип {kind}, получен {obj.kind}")
        if kind == "vm" and obj.parent_id == "server-a":
            legacy = session.get(Object, "server-a")
            if legacy and legacy.kind == "server" and legacy.parent_id == "rack-a":
                obj.parent_id = parent_id
        if obj.parent_id != parent_id:
            raise ValueError(
                f"{object_id}: ожидается родитель {parent_id}, получен {obj.parent_id}"
            )
        validate_object(session, obj)


def ensure_sources(session: Session) -> None:
    catalog = (
        ("agent-a", "vm-a", 1800, "AGENT_A_TOKEN"),
        ("agent-b", "vm-b", 1800, "AGENT_B_TOKEN"),
        ("sim", "vm-sim", 10, "AGENT_SIM_TOKEN"),
    )
    agent_token_names = [name for _, _, _, name in catalog]
    hashes = token_hashes_from_env(*SERVICE_TOKEN_NAMES, *agent_token_names)
    service_hashes = [hashes[name] for name in SERVICE_TOKEN_NAMES]

    conflict = source_with_service_token(session, service_hashes)
    if conflict is not None:
        raise ValueError(f"Сервисный токен совпадает с сохранённым токеном источника {conflict}")

    new_sources = []
    for source_id, vm_id, interval, name in catalog:
        source = session.get(Source, source_id)
        if source is None:
            source = Source(
                id=source_id, vm_id=vm_id, interval_seconds=interval,
                credential_hash=hashes[name],
            )
            validate_source(session, source)
            new_sources.append(source)
            continue

        if source.vm_id != vm_id:
            raise ValueError(
                f"Источник {source_id} привязан к ВМ {source.vm_id}, "
                f"ожидается ВМ {vm_id}. Проверьте соответствие в каталоге."
            )
        validate_source(session, source)
        if not compare_digest(source.credential_hash, hashes[name]):
            raise ValueError(
                f"{name} отличается от сохранённого секрета {source_id}. "
                "Требуется согласованная ротация."
            )

    session.add_all(new_sources)


def seed_objects() -> None:
    with SessionLocal() as session, session.begin():
        ensure_objects(session)


def seed_sources() -> None:
    with SessionLocal() as session, session.begin():
        ensure_sources(session)


def seed_catalog() -> None:
    with SessionLocal() as session, session.begin():
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(hashtext('zunami.seed'))"))
        ensure_objects(session)
        ensure_sources(session)


if __name__ == "__main__":
    seed_catalog()
