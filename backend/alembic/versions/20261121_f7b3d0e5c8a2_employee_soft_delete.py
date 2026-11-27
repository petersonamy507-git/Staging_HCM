"""employees.is_deleted: Employee List > Delete hides an employee instead of removing the row

Additive: one boolean column (0 for every existing employee) and its index.

Revision ID: f7b3d0e5c8a2
Revises: e6a2c9d4b7f1
Create Date: 2026-11-21 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f7b3d0e5c8a2'
down_revision: Union[str, None] = 'e6a2c9d4b7f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('employees', sa.Column('is_deleted', sa.Boolean(), server_default='0', nullable=False))
    op.create_index('ix_employees_is_deleted', 'employees', ['is_deleted'])


def downgrade() -> None:
    op.drop_index('ix_employees_is_deleted', table_name='employees')
    op.drop_column('employees', 'is_deleted')
