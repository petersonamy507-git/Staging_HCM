"""system logs (sign-ins, sign-outs and what people do)

Revision ID: e1a6b2c7d4f5
Revises: d9f5a1c6e3b4
Create Date: 2026-10-28 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e1a6b2c7d4f5'
down_revision: Union[str, None] = 'd9f5a1c6e3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('system_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('user_name', sa.String(length=190), nullable=False),
    sa.Column('action', sa.String(length=40), nullable=False),
    sa.Column('log_type', sa.String(length=30), nullable=False),
    sa.Column('module', sa.String(length=60), nullable=False),
    sa.Column('detail', sa.String(length=255), nullable=False),
    sa.Column('ip_address', sa.String(length=64), nullable=False),
    sa.Column('screen_resolution', sa.String(length=20), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_system_logs_created_at'), 'system_logs', ['created_at'], unique=False)
    op.create_index(op.f('ix_system_logs_log_type'), 'system_logs', ['log_type'], unique=False)
    op.create_index(op.f('ix_system_logs_module'), 'system_logs', ['module'], unique=False)
    op.create_index('ix_system_logs_user_action', 'system_logs', ['user_id', 'action'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_system_logs_user_action', table_name='system_logs')
    op.drop_index(op.f('ix_system_logs_module'), table_name='system_logs')
    op.drop_index(op.f('ix_system_logs_log_type'), table_name='system_logs')
    op.drop_index(op.f('ix_system_logs_created_at'), table_name='system_logs')
    op.drop_table('system_logs')
