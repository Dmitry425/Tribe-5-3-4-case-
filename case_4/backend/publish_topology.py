"""Публикация связи web-check → echo для уже зарегистрированных контейнеров."""

import argparse
from ipaddress import IPv4Address

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import NetdocHost, NetdocLink, NetdocService, Object

WEB_CHECK = "vm-a.web-check"
ECHO = "vm-b.echo"
CRITICALITIES = ("low", "medium", "high", "critical")


def check_catalog(db: Session) -> None:
    lock_order = (
        ("vm-a", WEB_CHECK),
        ("vm-b", ECHO),
    )
    for vm_id, container_id in lock_order:
        vm = db.get(Object, vm_id, with_for_update=True)
        if vm is None or vm.kind != "vm":
            raise ValueError(f"В каталоге нужна ВМ {vm_id}")

        container = db.get(Object, container_id, with_for_update=True)
        if container is None:
            raise ValueError(
                f"Контейнер {container_id} ещё не зарегистрирован"
            )

        if container.kind != "container" or container.parent_id != vm_id:
            raise ValueError(
                f"{container_id} должен быть контейнером ВМ {vm_id}"
            )


def _publish_host(
    db: Session,
    vm_id: str,
    ip: IPv4Address,
    *,
    update: bool,
) -> None:
    host = db.get(NetdocHost, vm_id, with_for_update=True)
    if host is None:
        new_host = NetdocHost(vm_id=vm_id, ip=ip)
        db.add(new_host)
        return

    if host.ip == ip:
        return

    if not update:
        raise ValueError(f"Для {vm_id} уже опубликован другой IP")

    host.ip = ip


def _publish_service(
    db: Session,
    container_id: str,
    vm_id: str,
    criticality: str,
    *,
    update: bool,
) -> None:
    service = db.get(NetdocService, container_id, with_for_update=True)
    if service is None:
        new_service = NetdocService(
            container_id=container_id,
            host_id=vm_id,
            criticality=criticality,
        )
        db.add(new_service)
        return

    if service.host_id != vm_id:
        raise ValueError(f"{container_id} опубликован на другой ВМ")

    if service.criticality == criticality:
        return

    if not update:
        raise ValueError(f"У {container_id} уже другая критичность")

    service.criticality = criticality


def publish_topology(
    *,
    vm_a_ip: IPv4Address,
    vm_b_ip: IPv4Address,
    web_check_criticality: str,
    echo_criticality: str,
    update: bool = False,
) -> None:
    hosts = (
        ("vm-a", vm_a_ip),
        ("vm-b", vm_b_ip),
    )
    services = (
        (WEB_CHECK, "vm-a", web_check_criticality),
        (ECHO, "vm-b", echo_criticality),
    )

    with SessionLocal() as db, db.begin():
        check_catalog(db)

        for vm_id, ip in hosts:
            _publish_host(db, vm_id, ip, update=update)
        db.flush()

        for container_id, vm_id, criticality in services:
            _publish_service(
                db,
                container_id,
                vm_id,
                criticality,
                update=update,
            )
        db.flush()

        link = NetdocLink(
            from_service_id=WEB_CHECK,
            to_service_id=ECHO,
            protocol="tcp",
            port=8082,
        )
        db.merge(link)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vm-a-ip", type=IPv4Address, required=True)
    parser.add_argument("--vm-b-ip", type=IPv4Address, required=True)
    parser.add_argument(
        "--web-check-criticality",
        choices=CRITICALITIES,
        required=True,
    )
    parser.add_argument(
        "--echo-criticality",
        choices=CRITICALITIES,
        required=True,
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="Разрешить изменение уже опубликованных IP и критичности",
    )
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    try:
        publish_topology(
            vm_a_ip=args.vm_a_ip,
            vm_b_ip=args.vm_b_ip,
            web_check_criticality=args.web_check_criticality,
            echo_criticality=args.echo_criticality,
            update=args.update,
        )
    except ValueError as error:
        parser.error(str(error))

    print("Топология опубликована: vm-a.web-check -> vm-b.echo, TCP/8082")


if __name__ == "__main__":
    main()
