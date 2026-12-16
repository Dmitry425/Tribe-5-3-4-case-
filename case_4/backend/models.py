from ipaddress import IPv4Address

from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import ForeignKey
from uuid import UUID
from datetime import datetime
from sqlalchemy import DateTime, func
from sqlalchemy import BigInteger, Double, String
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy import ForeignKeyConstraint


class Base(DeclarativeBase):
    pass


class Object(Base):
    __tablename__ = "objects"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
    kind: Mapped[str] = mapped_column(nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("objects.id"), nullable=True
    )

    __table_args__ = (
        CheckConstraint("kind IN ('datacenter', 'rack', 'server', 'vm', 'container')"),
    )

class Source(Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(primary_key=True)
    vm_id: Mapped[str] = mapped_column(
        ForeignKey("objects.id"), unique=True, nullable=False
    )
    interval_seconds: Mapped[int] = mapped_column(nullable=False)
    credential_hash: Mapped[str] = mapped_column(nullable=False)

    __table_args__ = (
        UniqueConstraint("credential_hash", name="uq_sources_credential_hash"),
        CheckConstraint("interval_seconds BETWEEN 10 AND 3600"),
    )



class Batch(Base):
    __tablename__ = "batches"

    source_id: Mapped[str] = mapped_column(
        ForeignKey("sources.id"), primary_key=True
    )
    batch_id: Mapped[UUID] = mapped_column(
        primary_key=True, nullable=False
    )
    payload_hash: Mapped[str] = mapped_column(nullable=False)
    sample_count: Mapped[int] = mapped_column(nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    __table_args__ = (
        CheckConstraint("sample_count BETWEEN 1 AND 500"),
    )


class Sample(Base):
    __tablename__ = "samples"

    batch_id: Mapped[UUID] = mapped_column(nullable=False)
    source_id: Mapped[str] = mapped_column(nullable=False)
    object_id: Mapped[str] = mapped_column(
        ForeignKey("objects.id"), primary_key=True
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    runtime_state: Mapped[str] = mapped_column(nullable=False)
    cpu_pct: Mapped[float | None] = mapped_column(
        Double, nullable=True
    )
    memory_used_bytes: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )

    __table_args__ = (
        CheckConstraint("cpu_pct <= 100 AND cpu_pct >= 0"),
        CheckConstraint("memory_used_bytes >= 0"),
        CheckConstraint("runtime_state IN ('stopped', 'running')"),
        CheckConstraint(
            "(runtime_state = 'running') OR "
            "((memory_used_bytes IS NULL) AND (cpu_pct IS NULL))"
        ),
        ForeignKeyConstraint(
            ["batch_id", "source_id"],
            ["batches.batch_id", "batches.source_id"],
        ),
    )


class FeedHead(Base):
    __tablename__ = "feed_head"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    last_sequence: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )

    __table_args__ = (
        CheckConstraint("id = 1"),
        CheckConstraint("last_sequence >= 0"),
    )


class MetricEvent(Base):
    __tablename__ = "metric_events"

    sequence: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False
    )
    object_id: Mapped[str] = mapped_column(nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )
    source_id: Mapped[str] = mapped_column(
        ForeignKey("sources.id"), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["object_id", "observed_at"],
            ["samples.object_id", "samples.observed_at"],
        ),
    )


class NetdocHost(Base):
    __tablename__ = "netdoc_hosts"

    vm_id: Mapped[str] = mapped_column(ForeignKey("objects.id"), primary_key=True)
    ip: Mapped[IPv4Address] = mapped_column(INET().with_variant(String(15), "sqlite"))

    __table_args__ = (
        CheckConstraint(
            "family(ip) = 4 AND masklen(ip) = 32", name="ck_netdoc_hosts_ipv4"
        ).ddl_if(dialect="postgresql"),
    )


class NetdocService(Base):
    __tablename__ = "netdoc_services"

    container_id: Mapped[str] = mapped_column(ForeignKey("objects.id"), primary_key=True)
    host_id: Mapped[str] = mapped_column(ForeignKey("netdoc_hosts.vm_id"))
    criticality: Mapped[str]

    __table_args__ = (
        CheckConstraint(
            "criticality IN ('low', 'medium', 'high', 'critical')",
            name="ck_netdoc_services_criticality",
        ),
    )


class NetdocLink(Base):
    __tablename__ = "netdoc_links"

    from_service_id: Mapped[str] = mapped_column(
        ForeignKey("netdoc_services.container_id"), primary_key=True
    )
    to_service_id: Mapped[str] = mapped_column(
        ForeignKey("netdoc_services.container_id"), primary_key=True
    )
    protocol: Mapped[str] = mapped_column(primary_key=True)
    port: Mapped[int] = mapped_column(primary_key=True)

    __table_args__ = (
        CheckConstraint("protocol IN ('tcp', 'udp')", name="ck_netdoc_links_protocol"),
        CheckConstraint("port BETWEEN 1 AND 65535", name="ck_netdoc_links_port"),
    )
