"""add app_logs table

Revision ID: a3b8c9d1e2f4
Revises: f7721fed3503
Create Date: 2026-12-08 19:55:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a3b8c9d1e2f4'
down_revision = 'f7721fed3503'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'app_logs',
        sa.Column(
            'id',
            sa.Integer().with_variant(sa.BigInteger(), 'postgresql'),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('CURRENT_TIMESTAMP'),
            nullable=False,
        ),
        sa.Column('level', sa.String(length=16), nullable=False),
        sa.Column('logger_name', sa.String(length=128), nullable=False),
        sa.Column('trace_id', sa.String(length=64), nullable=True),
        sa.Column('method', sa.String(length=16), nullable=True),
        sa.Column('path', sa.String(length=255), nullable=True),
        sa.Column('status_code', sa.SmallInteger(), nullable=True),
        sa.Column('duration_ms', sa.Float(), nullable=True),
        sa.Column('subject', sa.String(length=128), nullable=True),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('exc_text', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('app_logs', schema=None) as batch_op:
        batch_op.create_index('idx_app_logs_created_at', [sa.literal_column('created_at DESC')], unique=False)
        batch_op.create_index(
            'idx_app_logs_level_created', ['level', sa.literal_column('created_at DESC')], unique=False
        )
        batch_op.create_index('idx_app_logs_trace_id', ['trace_id'], unique=False)


def downgrade():
    with op.batch_alter_table('app_logs', schema=None) as batch_op:
        batch_op.drop_index('idx_app_logs_trace_id')
        batch_op.drop_index('idx_app_logs_level_created')
        batch_op.drop_index('idx_app_logs_created_at')

    op.drop_table('app_logs')
