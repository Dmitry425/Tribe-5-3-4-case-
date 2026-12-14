from fastapi import APIRouter
from sqlalchemy import select

from backend.models import NetdocHost, NetdocLink, NetdocService, Object
from backend.read_api import Database
from contracts.v1.models import Host, Link, Service, Topology


router = APIRouter(prefix="/api/v1/integrations/netdoc", tags=["netdoc"])


@router.get(
    "/topology",
    operation_id="exportTopology",
    summary="Скачать входной JSON для загрузчика кейса №3",
)
def export_topology(db: Database) -> Topology:
    db.connection(execution_options={"isolation_level": "REPEATABLE READ"})

    host_query = (
        select(NetdocHost.vm_id, Object.name, NetdocHost.ip)
        .join(Object, Object.id == NetdocHost.vm_id)
        .where(Object.kind == "vm")
        .order_by(NetdocHost.vm_id)
    )
    hosts = []
    host_ids = set()
    for vm_id, name, ip in db.execute(host_query):
        hosts.append(Host(id=vm_id, name=name, ip=ip))
        host_ids.add(vm_id)

    service_query = (
        select(
            NetdocService.container_id,
            Object.name,
            NetdocService.host_id,
            NetdocService.criticality,
        )
        .join(Object, Object.id == NetdocService.container_id)
        .where(Object.kind == "container", Object.parent_id == NetdocService.host_id)
        .order_by(NetdocService.container_id)
    )
    services = []
    service_ids = set()
    for container_id, name, host_id, criticality in db.execute(service_query):
        if host_id not in host_ids:
            continue
        service = Service(
            id=container_id, name=name, host_id=host_id, criticality=criticality
        )
        services.append(service)
        service_ids.add(container_id)

    link_query = select(NetdocLink).order_by(
        NetdocLink.from_service_id,
        NetdocLink.to_service_id,
        NetdocLink.protocol,
        NetdocLink.port,
    )
    links = []
    for row in db.scalars(link_query):
        if (
            row.from_service_id not in service_ids
            or row.to_service_id not in service_ids
        ):
            continue
        links.append(Link(
            from_service_id=row.from_service_id,
            to_service_id=row.to_service_id,
            protocol=row.protocol,
            port=row.port,
        ))

    return Topology(schema_version="1.0", hosts=hosts, services=services, links=links)
