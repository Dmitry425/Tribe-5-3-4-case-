"""Shared wire types for the monitoring API and NetDoc export."""

import re
from datetime import datetime, timedelta
from ipaddress import IPv4Address
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def check_timestamp_input(value):
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|\+00:00)", value
    ):
        raise ValueError("Ожидается время UTC в RFC 3339, например 2026-11-28T04:00:00Z")
    return value


def check_utc(value: datetime):
    if value.utcoffset() != timedelta(0):
        raise ValueError("Требуется UTC")
    return value


UtcTime = Annotated[datetime, BeforeValidator(check_timestamp_input), AfterValidator(check_utc),
                    Field(description="RFC 3339 UTC, суффикс Z или +00:00, до 6 знаков долей секунды.")]
ObjectId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,95}$")]
Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]
Interval = Annotated[int, Field(strict=True, ge=10, le=3600)]
Cpu = Annotated[float, Field(strict=True, ge=0, le=100, description="Проценты мощности всех vCPU данной ВМ.")]
Bytes = Annotated[int, Field(strict=True, ge=0, description="Байты использованной оперативной памяти.")]
Kind = Literal["datacenter", "rack", "server", "vm", "container"]


class InfraObject(WireModel):
    id: ObjectId
    parent_id: ObjectId | None
    kind: Kind
    name: Name
    source_id: ObjectId | None


class Inventory(WireModel):
    items: list[InfraObject]


class ContainerInput(WireModel):
    name: Name


class Sample(WireModel):
    object_id: ObjectId
    observed_at: UtcTime
    runtime_state: Literal["running", "stopped"]
    cpu_pct: Cpu | None
    memory_used_bytes: Bytes | None

    @model_validator(mode="after")
    def stopped_has_no_measurements(self):
        if self.runtime_state == "stopped" and (self.cpu_pct is not None or self.memory_used_bytes is not None):
            raise ValueError("Для stopped оба показателя должны быть null")
        return self


class Batch(WireModel):
    batch_id: UUID
    source_id: ObjectId
    samples: Annotated[list[Sample], Field(min_length=1, max_length=500)]


class Receipt(WireModel):
    batch_id: UUID
    result: Literal["accepted", "duplicate"]
    inserted_samples: int = Field(ge=0)


class Latest(WireModel):
    object_id: ObjectId
    interval_seconds: Interval
    status: Literal["ok", "high_cpu", "stopped", "no_data"]
    sample: Sample | None


class HistoryPage(WireModel):
    items: list[Sample]
    next_after: UtcTime | None


class Event(WireModel):
    sequence: int = Field(ge=1)
    source_id: ObjectId
    sample: Sample


class Feed(WireModel):
    items: list[Event]
    next_cursor: int = Field(ge=0)


class IntervalInput(WireModel):
    interval_seconds: Interval


class Settings(IntervalInput):
    source_id: ObjectId


class Host(WireModel):
    id: ObjectId
    name: Name
    ip: IPv4Address


class Service(WireModel):
    id: ObjectId
    name: Name
    host_id: ObjectId
    criticality: Literal["low", "medium", "high", "critical"]


class Link(WireModel):
    from_service_id: ObjectId
    to_service_id: ObjectId
    protocol: Literal["tcp", "udp"]
    port: int = Field(ge=1, le=65535)


class Topology(WireModel):
    schema_version: Literal["1.0"]
    hosts: list[Host]
    services: list[Service]
    links: list[Link]

    @model_validator(mode="after")
    def check_references(self):
        hosts = {host.id for host in self.hosts}
        services = {service.id for service in self.services}
        if len(hosts) != len(self.hosts) or len(services) != len(self.services):
            raise ValueError("Повтор ID хоста или сервиса")
        if any(service.host_id not in hosts for service in self.services):
            raise ValueError("Неизвестный хост сервиса")
        if any(link.from_service_id not in services or link.to_service_id not in services for link in self.links):
            raise ValueError("Неизвестный сервис в связи")
        return self


class Health(WireModel):
    status: Literal["ok"]


class Issue(WireModel):
    field: str
    message: str


class Error(WireModel):
    code: str
    message: str
    details: list[Issue]
