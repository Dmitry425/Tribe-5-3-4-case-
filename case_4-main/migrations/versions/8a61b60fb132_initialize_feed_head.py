from alembic import op


revision = "8a61b60fb132"
down_revision = "c4f7a16d0b32"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO feed_head (id, last_sequence)
        SELECT 1, COALESCE(MAX(sequence), 0) FROM metric_events
        ON CONFLICT (id) DO UPDATE
        SET last_sequence = EXCLUDED.last_sequence
        WHERE feed_head.last_sequence < EXCLUDED.last_sequence
        """
    )


def downgrade() -> None:
    pass
