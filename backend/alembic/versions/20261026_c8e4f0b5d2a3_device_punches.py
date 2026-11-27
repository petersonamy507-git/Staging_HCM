"""device punches

Revision ID: c8e4f0b5d2a3
Revises: b7d3e9a4c1f2
Create Date: 2026-10-26 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c8e4f0b5d2a3'
down_revision: Union[str, None] = 'b7d3e9a4c1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('device_punches',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('punch_code', sa.String(length=40), nullable=False),
    sa.Column('employee_id', sa.Integer(), nullable=True),
    sa.Column('punched_at', sa.DateTime(), nullable=False),
    sa.Column('device', sa.String(length=160), server_default='', nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('punch_code', 'punched_at', 'device', name='uq_device_punch')
    )
    op.create_index(op.f('ix_device_punches_employee_id'), 'device_punches', ['employee_id'], unique=False)
    op.create_index(op.f('ix_device_punches_punched_at'), 'device_punches', ['punched_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_device_punches_punched_at'), table_name='device_punches')
    op.drop_index(op.f('ix_device_punches_employee_id'), table_name='device_punches')
    op.drop_table('device_punches')
