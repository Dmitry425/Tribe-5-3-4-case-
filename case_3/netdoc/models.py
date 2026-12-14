
from pydantic import (
    BaseModel,
    IPvAnyAddress,
    Field,
    model_validator,
    StringConstraints
)
from typing import Literal, Annotated


NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1)
]


class Host(BaseModel):
    id: NonEmptyString
    name: NonEmptyString
    ip: IPvAnyAddress


class Service(BaseModel):
    id: NonEmptyString
    name: NonEmptyString
    host_id: NonEmptyString
    criticality: Literal["low", "medium", "high", "critical"]


class Link(BaseModel):
    from_service_id: NonEmptyString
    to_service_id: NonEmptyString
    protocol: NonEmptyString
    port: int = Field(ge=1, le=65535)


class Network(BaseModel):
    schema_version: Literal["1.0"]
    hosts: list[Host]
    services: list[Service]
    links: list[Link]

    @model_validator(mode="after")
    def validate_network(self):
        if not self.hosts:
            raise ValueError(
                "Сеть должна содержать хотя бы один хост"
            )

        host_ids = [host.id for host in self.hosts]

        if len(host_ids) != len(set(host_ids)):
            raise ValueError(
                "ID хостов должны быть уникальными"
            )

        service_ids = [service.id for service in self.services]

        if len(service_ids) != len(set(service_ids)):
            raise ValueError(
                "ID сервисов должны быть уникальными"
            )

        for service in self.services:
            if service.host_id not in host_ids:
                raise ValueError(
                    f"Сервис '{service.id}' ссылается "
                    f"на несуществующий хост '{service.host_id}'"
                )

        for link in self.links:
            if link.from_service_id not in service_ids:
                raise ValueError(
                    f"Начальный сервис '{link.from_service_id}' "
                    "в соединении не существует"
                )

            if link.to_service_id not in service_ids:
                raise ValueError(
                    f"Конечный сервис '{link.to_service_id}' "
                    "в соединении не существует"
                )

        return self
