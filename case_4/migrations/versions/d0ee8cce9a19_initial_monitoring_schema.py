from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd0ee8cce9a19'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('feed_head',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('last_sequence', sa.BigInteger(), nullable=False),
    sa.CheckConstraint('id = 1'),
    sa.CheckConstraint('last_sequence >= 0'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('objects',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('parent_id', sa.String(), nullable=True),
    sa.CheckConstraint("kind IN ('datacenter', 'rack', 'server', 'vm', 'container')"),
    sa.ForeignKeyConstraint(['parent_id'], ['objects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('sources',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('vm_id', sa.String(), nullable=False),
    sa.Column('interval_seconds', sa.Integer(), nullable=False),
    sa.Column('credential_hash', sa.String(), nullable=False),
    sa.CheckConstraint('interval_seconds BETWEEN 10 AND 3600'),
    sa.ForeignKeyConstraint(['vm_id'], ['objects.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('vm_id')
    )
    op.create_table('batches',
    sa.Column('source_id', sa.String(), nullable=False),
    sa.Column('batch_id', sa.Uuid(), nullable=False),
    sa.Column('payload_hash', sa.String(), nullable=False),
    sa.Column('sample_count', sa.Integer(), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('sample_count BETWEEN 1 AND 500'),
    sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ),
    sa.PrimaryKeyConstraint('source_id', 'batch_id')
    )
    op.create_table('samples',
    sa.Column('batch_id', sa.Uuid(), nullable=False),
    sa.Column('source_id', sa.String(), nullable=False),
    sa.Column('object_id', sa.String(), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('runtime_state', sa.String(), nullable=False),
    sa.Column('cpu_pct', sa.Double(), nullable=True),
    sa.Column('memory_used_bytes', sa.BigInteger(), nullable=True),
    sa.CheckConstraint("(runtime_state = 'running') OR ((memory_used_bytes IS NULL) AND (cpu_pct IS NULL))"),
    sa.CheckConstraint("runtime_state IN ('stopped', 'running')"),
    sa.CheckConstraint('cpu_pct <= 100 AND cpu_pct >= 0'),
    sa.CheckConstraint('memory_used_bytes >= 0'),
    sa.ForeignKeyConstraint(['batch_id', 'source_id'], ['batches.batch_id', 'batches.source_id'], ),
    sa.ForeignKeyConstraint(['object_id'], ['objects.id'], ),
    sa.PrimaryKeyConstraint('object_id', 'observed_at')
    )
    op.create_table('metric_events',
    sa.Column('sequence', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('object_id', sa.String(), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('source_id', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['object_id', 'observed_at'], ['samples.object_id', 'samples.observed_at'], ),
    sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ),
    sa.PrimaryKeyConstraint('sequence')
    )


def downgrade() -> None:
    op.drop_table('metric_events')
    op.drop_table('samples')
    op.drop_table('batches')
    op.drop_table('sources')
    op.drop_table('objects')
    op.drop_table('feed_head')
