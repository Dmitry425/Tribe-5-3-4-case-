
import pytest
from pydantic import ValidationError

from netdoc.models import Host, Service, Link, Network


host_1 = Host(
    id="vm-a",
    name="VM A",
    ip="192.0.2.10"
)

service_1 = Service(
    id="vm-a.web-check",
    name="Проверка HTTP",
    host_id="vm-a",
    criticality="medium"
)

service_2 = Service(
    id="vm-b.echo",
    name="Учебный HTTP",
    host_id="vm-a",
    criticality="high"
)


def test_valid_network():
    link = Link(
        from_service_id="vm-a.web-check",
        to_service_id="vm-b.echo",
        protocol="tcp",
        port=8082
    )

    network = Network(
        schema_version="1.0",
        hosts=[host_1],
        services=[service_1, service_2],
        links=[link]
    )

    assert network is not None


def test_invalid_host():
    invalid_service = Service(
        id="invalid.service",
        name="Invalid service",
        host_id="unknown-host",
        criticality="low"
    )

    with pytest.raises(ValueError):
        Network(
            schema_version="1.0",
            hosts=[host_1],
            services=[invalid_service],
            links=[]
        )


def test_invalid_connection_from():
    invalid_link = Link(
        from_service_id="unknown-service",
        to_service_id="vm-a.web-check",
        protocol="tcp",
        port=8082
    )

    with pytest.raises(ValueError):
        Network(
            schema_version="1.0",
            hosts=[host_1],
            services=[service_1],
            links=[invalid_link]
        )


def test_invalid_connection_to():
    invalid_link = Link(
        from_service_id="vm-a.web-check",
        to_service_id="unknown-service",
        protocol="tcp",
        port=8082
    )

    with pytest.raises(ValueError):
        Network(
            schema_version="1.0",
            hosts=[host_1],
            services=[service_1],
            links=[invalid_link]
        )


def test_invalid_schema_version():
    with pytest.raises(ValidationError):
        Network(
            schema_version="2.0",
            hosts=[host_1],
            services=[],
            links=[]
        )


def test_duplicate_host_id():
    duplicate_host = Host(
        id="vm-a",
        name="VM B",
        ip="192.0.2.11"
    )

    with pytest.raises(ValueError, match="ID хостов должны быть уникальными"):
        Network(
            schema_version="1.0",
            hosts=[host_1, duplicate_host],
            services=[],
            links=[]
        )


def test_duplicate_service_id():
    duplicate_service = Service(
        id="vm-a.web-check",
        name="Другой сервис",
        host_id="vm-a",
        criticality="low"
    )

    with pytest.raises(ValueError, match="ID сервисов должны быть уникальными"):
        Network(
            schema_version="1.0",
            hosts=[host_1],
            services=[service_1, duplicate_service],
            links=[]
        )


def test_empty_host_name():
    with pytest.raises(ValidationError):
        Host(
            id="vm-a",
            name="   ",
            ip="192.0.2.10"
        )


def test_empty_service_name():
    with pytest.raises(ValidationError):
        Service(
            id="service-1",
            name="",
            host_id="vm-a",
            criticality="low"
        )


def test_empty_host_id():
    with pytest.raises(ValidationError):
        Host(
            id="",
            name="VM A",
            ip="192.0.2.10"
        )


def test_empty_service_id():
    with pytest.raises(ValidationError):
        Service(
            id="   ",
            name="Service",
            host_id="vm-a",
            criticality="low"
        )


def test_empty_protocol():
    with pytest.raises(ValidationError):
        Link(
            from_service_id="service-1",
            to_service_id="service-2",
            protocol="   ",
            port=8082
        )
