"""separate permissions for System Logs: Data Logs and User Last Login

Whoever held read:audit (template or personal grant) keeps seeing both tabs: the new permissions are added next to it.

Revision ID: e6a2c9d4b7f1
Revises: d5f1b8c3a2e4
Create Date: 2026-11-11 10:00:00.000000
"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e6a2c9d4b7f1'
down_revision: Union[str, None] = 'd5f1b8c3a2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW = {
    'read': ('read:datalog', 'read:lastlogin'),
    'write': ('write:datalog', 'write:lastlogin'),
    'delete': ('delete:datalog', 'delete:lastlogin'),
    'approve': ('approve:datalog', 'approve:lastlogin'),
}


def _extend(values):
    if isinstance(values, str):
        values = json.loads(values)
    values = list(values or [])
    for verb, added in NEW.items():
        if f'{verb}:audit' in values:
            values += [item for item in added if item not in values]
    return values


def upgrade() -> None:
    bind = op.get_bind()
    for table, column in (('role_templates', 'permissions'), ('employee_permissions', 'granted')):
        for row_id, values in bind.execute(sa.text(f'SELECT id, {column} FROM {table}')).fetchall():
            updated = _extend(values)
            current = json.loads(values) if isinstance(values, str) else list(values or [])
            if updated != current:
                bind.execute(sa.text(f'UPDATE {table} SET {column} = :v WHERE id = :i'), {'v': json.dumps(updated), 'i': row_id})


def downgrade() -> None:
    pass
