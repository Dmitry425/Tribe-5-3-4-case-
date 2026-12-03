from netdoc.models import Network

def network_to_puml(network : Network) -> str:
    result = []
    result.append('@startuml')
    for host in network.hosts:
        result.append(f'node "{host.name}" {{')
        for service in network.services:
            if service.host_id == host.id:
                result.append(f'component "{service.name}" as {service.id.replace(".", "_").replace("-", "_")}')
        result.append('}')
    for link in network.links:
        for service in network.services:
            if service.id == link.from_service_id:
                from_service = service
            if service.id == link.to_service_id:
                to_service = service
        result.append(f'{from_service.id.replace(".", "_").replace("-", "_")} --> {to_service.id.replace(".", "_").replace("-", "_")} : {link.protocol}:{link.port}')
        
    
    result.append('@enduml')

    return "\n".join(result)

def services_to_puml(network: Network) -> str:
    result = []
    result.append('@startuml')


    for service in network.services:
        result.append(f'component "{service.name}" as {service.id.replace(".", "_").replace("-", "_")}')
    for link in network.links:
        for service in network.services:
            if service.id == link.from_service_id:
                from_service = service
            if service.id == link.to_service_id:
                to_service = service
        result.append(f'{from_service.id.replace(".", "_").replace("-", "_")} --> {to_service.id.replace(".", "_").replace("-", "_")} : {link.protocol}:{link.port}')
    result.append('@enduml')

    return "\n".join(result)

def criticality_to_puml(network: Network) -> str:
    result = []
    result.append('@startuml')
    for criticality in ["low", "medium", "high", "critical"]:
        result.append(f'package "{criticality}" {{')
        for service in network.services:
            if service.criticality == criticality:
                result.append(f'component "{service.name}" as {service.id.replace(".", "_").replace("-", "_")}')
        result.append('}')                
    for link in network.links:
        for service in network.services:
            if service.id == link.from_service_id:
                from_service = service
            if service.id == link.to_service_id:
                to_service = service
        result.append(f'{from_service.id.replace(".", "_").replace("-", "_")} --> {to_service.id.replace(".", "_").replace("-", "_")} : {link.protocol}:{link.port}')
    result.append('@enduml')

    return "\n".join(result)