"""users.token_version: Sign Out (and a deactivation or change of role) ends the sign-in tokens issued before it

Additive: one integer column, 0 for every existing login. Tokens issued before this migration carry no version and count as 0, so nobody is signed out by it.

Revision ID: a8c4e1f6d9b3
Revises: f7b3d0e5c8a2
Create Date: 2026-11-24 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a8c4e1f6d9b3'
down_revision: Union[str, None] = 'f7b3d0e5c8a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('token_version', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('users', 'token_version')
