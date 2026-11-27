"""entity rights (the employee groups a login may work with)

Revision ID: f2b7c3d8e5a6
Revises: e1a6b2c7d4f5
Create Date: 2026-10-28 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f2b7c3d8e5a6'
down_revision: Union[str, None] = 'e1a6b2c7d4f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('employee_permissions', sa.Column('entities', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('employee_permissions', 'entities')
