"""device punch state

Revision ID: a3c8d1e6f9b2
Revises: f2b7c3d8e5a6
Create Date: 2026-10-30 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3c8d1e6f9b2'
down_revision: Union[str, None] = 'f2b7c3d8e5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('device_punches', sa.Column('state', sa.String(length=8), server_default='', nullable=False))


def downgrade() -> None:
    op.drop_column('device_punches', 'state')
