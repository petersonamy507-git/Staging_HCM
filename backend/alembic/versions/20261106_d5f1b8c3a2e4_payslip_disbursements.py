"""payslip disbursement ledger

Revision ID: d5f1b8c3a2e4
Revises: c4e9a7b2d1f3
Create Date: 2026-11-06 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5f1b8c3a2e4'
down_revision: Union[str, None] = 'c4e9a7b2d1f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'payslip_disbursements',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('payslip_id', sa.Integer(), nullable=False),
        sa.Column('employee_id', sa.Integer(), nullable=False),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('month', sa.Integer(), nullable=False),
        sa.Column('payslip_type', sa.String(length=30), nullable=False),
        sa.Column('action', sa.String(length=20), nullable=False),
        sa.Column('amount', sa.Numeric(14, 2), nullable=False),
        sa.Column('by_name', sa.String(length=160), nullable=False),
        sa.Column('remark', sa.String(length=500), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    for column in ('payslip_id', 'employee_id', 'year', 'month', 'action'):
        op.create_index(f'ix_payslip_disbursements_{column}', 'payslip_disbursements', [column])
    # The payslips already disbursed get one "Disbursed" row, so the ledger starts complete.
    op.execute(
        "INSERT INTO payslip_disbursements (payslip_id, employee_id, year, month, payslip_type, action, amount, by_name, remark) "
        "SELECT id, employee_id, year, month, payslip_type, 'Disbursed', net, 'Before the ledger', '' FROM payslips WHERE disbursed = 1"
    )


def downgrade() -> None:
    op.drop_table('payslip_disbursements')
