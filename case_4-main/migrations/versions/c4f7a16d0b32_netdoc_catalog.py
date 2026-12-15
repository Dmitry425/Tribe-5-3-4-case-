import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import INET


revision = "c4f7a16d0b32"
down_revision = "72f34c9ab081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "netdoc_hosts",
        sa.Column("vm_id", sa.String(), sa.ForeignKey("objects.id"), primary_key=True),
        sa.Column("ip", INET(), nullable=False),
        sa.CheckConstraint(
            "family(ip) = 4 AND masklen(ip) = 32", name="ck_netdoc_hosts_ipv4"
        ),
    )
    op.create_table(
        "netdoc_services",
        sa.Column(
            "container_id", sa.String(), sa.ForeignKey("objects.id"), primary_key=True
        ),
        sa.Column(
            "host_id", sa.String(), sa.ForeignKey("netdoc_hosts.vm_id"), nullable=False
        ),
        sa.Column("criticality", sa.String(), nullable=False),
        sa.CheckConstraint(
            "criticality IN ('low', 'medium', 'high', 'critical')",
            name="ck_netdoc_services_criticality",
        ),
    )
    op.create_table(
        "netdoc_links",
        sa.Column(
            "from_service_id",
            sa.String(),
            sa.ForeignKey("netdoc_services.container_id"),
            primary_key=True,
        ),
        sa.Column(
            "to_service_id",
            sa.String(),
            sa.ForeignKey("netdoc_services.container_id"),
            primary_key=True,
        ),
        sa.Column("protocol", sa.String(), primary_key=True),
        sa.Column("port", sa.Integer(), primary_key=True),
        sa.CheckConstraint(
            "protocol IN ('tcp', 'udp')", name="ck_netdoc_links_protocol"
        ),
        sa.CheckConstraint("port BETWEEN 1 AND 65535", name="ck_netdoc_links_port"),
    )


def downgrade() -> None:
    op.drop_table("netdoc_links")
    op.drop_table("netdoc_services")
    op.drop_table("netdoc_hosts")
