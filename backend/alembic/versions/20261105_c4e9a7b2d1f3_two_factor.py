"""two factor sign-in

Revision ID: c4e9a7b2d1f3
Revises: a3c8d1e6f9b2
Create Date: 2026-11-05 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4e9a7b2d1f3'
down_revision: Union[str, None] = 'a3c8d1e6f9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('totp_secret', sa.String(length=255), nullable=True))
    op.add_column('users', sa.Column('totp_enabled', sa.Boolean(), server_default='0', nullable=False))
    op.add_column('users', sa.Column('totp_step', sa.Integer(), server_default='0', nullable=False))
    op.add_column('users', sa.Column('totp_recovery', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'totp_recovery')
    op.drop_column('users', 'totp_step')
    op.drop_column('users', 'totp_enabled')
    op.drop_column('users', 'totp_secret')
