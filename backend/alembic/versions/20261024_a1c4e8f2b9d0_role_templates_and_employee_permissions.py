"""role templates and employee permissions

Revision ID: a1c4e8f2b9d0
Revises: 67107a453748
Create Date: 2026-10-24 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c4e8f2b9d0'
down_revision: Union[str, None] = '67107a453748'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'role_templates',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('permissions', sa.JSON(), nullable=False),
        sa.Column('created_by', sa.String(length=160), nullable=False),
        sa.Column('modified_by', sa.String(length=160), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_table(
        'employee_permissions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('employee_id', sa.Integer(), nullable=False),
        sa.Column('granted', sa.JSON(), nullable=False),
        sa.Column('revoked', sa.JSON(), nullable=False),
        sa.Column('modified_by', sa.String(length=160), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_employee_permissions_employee_id'), 'employee_permissions', ['employee_id'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_employee_permissions_employee_id'), table_name='employee_permissions')
    op.drop_table('employee_permissions')
    op.drop_table('role_templates')
