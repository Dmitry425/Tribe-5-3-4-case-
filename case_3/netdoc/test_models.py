
import pytest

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
