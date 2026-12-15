from alembic import op

revision = "72f34c9ab081"
down_revision = "d0ee8cce9a19"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_sources_credential_hash", "sources", ["credential_hash"])


def downgrade() -> None:
    op.drop_constraint("uq_sources_credential_hash", "sources", type_="unique")
