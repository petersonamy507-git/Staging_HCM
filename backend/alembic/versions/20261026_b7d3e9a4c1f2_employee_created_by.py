"""employee created_by and modified_by

Revision ID: b7d3e9a4c1f2
Revises: a1c4e8f2b9d0
Create Date: 2026-10-26 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7d3e9a4c1f2'
down_revision: Union[str, None] = 'a1c4e8f2b9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('employees', sa.Column('created_by', sa.String(length=160), server_default='', nullable=False))
    op.add_column('employees', sa.Column('modified_by', sa.String(length=160), server_default='', nullable=False))


def downgrade() -> None:
    op.drop_column('employees', 'modified_by')
    op.drop_column('employees', 'created_by')
