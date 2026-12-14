from netdoc.models import Network
from collections import Counter

def validate_services(network: Network):
    if not network.services:
        raise ValueError("Невозможно построить диаграмму: сеть не содержит сервисов")

def make_alias(value: str, prefix: str) -> str:
    normalized = value.replace(".", "_").replace("-", "_")

    result = []
    for char in normalized:
        if char.isascii() and (char.isalnum() or char == "_"):
            result.append(char)
        else:
            result.append("_")

    normalized = ''.join(result)
    return f"{prefix}_{normalized}" if prefix else normalized


def build_aliases(network: Network) -> tuple[dict, dict]:
    host_aliases = {}
    service_aliases = {}

    used_aliases = set()

    def unique_alias(value: str, prefix: str) -> str:
        base = make_alias(value, prefix)
        alias = base
        counter = 2

        while alias in used_aliases:
            alias = f"{base}_{counter}"
            counter += 1

        used_aliases.add(alias)
        return alias

    for host in network.hosts:
        host_aliases[host.id] = unique_alias(host.id, "host")

    for service in network.services:
        service_aliases[service.id] = unique_alias(service.id, "")

    return host_aliases, service_aliases


def safe_label(value: str) -> str:
    value = str(value)

    result = []

    for char in value:
        if char in ("\n", "\r", "\t"):
            result.append(" ")
        elif char == "\\":
            result.append("\\\\")
        elif char == '"':
            result.append('\\"')
        elif ord(char) < 32 or ord(char) == 127:
            result.append(" ")
        else:
            result.append(char)

    return "".join(result)


def host_label(host, name_counts: Counter) -> str:
    if name_counts[host.name] > 1:
        return safe_label(f"{host.name} ({host.ip})")

    return safe_label(host.name)


def build_links(network: Network, service_aliases: dict) -> list[str]:
    result = []

    for link in network.links:
        from_alias = service_aliases[link.from_service_id]
        to_alias = service_aliases[link.to_service_id]

        protocol = safe_label(f"{link.protocol}:{link.port}")

        result.append(
            f"{from_alias} --> {to_alias} : {protocol}"
        )

    return result


def network_to_puml(network: Network) -> str:
    result = ["@startuml"]

    host_aliases, service_aliases = build_aliases(network)

    name_counts = Counter(host.name for host in network.hosts)

    services_by_host = {
        host.id: [] for host in network.hosts
    }

    for service in network.services:
        services_by_host[service.host_id].append(service)

    for host in network.hosts:
        alias = host_aliases[host.id]
        label = host_label(host, name_counts)

        result.append(f'node "{label}" as {alias} {{')

        for service in services_by_host[host.id]:
            service_alias = service_aliases[service.id]
            service_label = safe_label(service.name)

            result.append(
                f'component "{service_label}" as {service_alias}'
            )

        result.append("}")

    result.extend(build_links(network, service_aliases))
    result.append("@enduml")

    return "\n".join(result)


def services_to_puml(network: Network) -> str:
    validate_services(network)
    result = ["@startuml"]

    _, service_aliases = build_aliases(network)

    for service in network.services:
        alias = service_aliases[service.id]
        label = safe_label(service.name)

        result.append(
            f'component "{label}" as {alias}'
        )

    result.extend(build_links(network, service_aliases))
    result.append("@enduml")

    return "\n".join(result)


def criticality_to_puml(network: Network) -> str:
    validate_services(network)
    result = ["@startuml"]

    _, service_aliases = build_aliases(network)

    for criticality in ["low", "medium", "high", "critical"]:
        result.append(f'package "{criticality}" {{')

        for service in network.services:
            if service.criticality == criticality:
                alias = service_aliases[service.id]
                label = safe_label(service.name)

                result.append(
                    f'component "{label}" as {alias}'
                )

        result.append("}")

    result.extend(build_links(network, service_aliases))
    result.append("@enduml")

    return "\n".join(result)
