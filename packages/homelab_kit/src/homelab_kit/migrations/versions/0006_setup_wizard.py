"""setup wizard: instance settings and the setup lock

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-15 21:30:00.000000
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Apply this migration. An install that already has an admin is set up: lock the wizard for it."""
    op.create_table('instance_settings',
    sa.Column('key', sa.Text(), nullable=False),
    sa.Column('value', sa.JSON(), nullable=False),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('key'),
    )
    setup_state = op.create_table('setup_state',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('completed_at', sa.Text(), nullable=False),
    sa.Column('via', sa.Text(), nullable=False),
    sa.Column('admin', sa.Text(), nullable=False),
    sa.CheckConstraint('id = 1', name='ck_setup_state_single_row'),
    sa.PrimaryKeyConstraint('id'),
    )
    admin = op.get_bind().execute(
        sa.text("SELECT username FROM users WHERE role = 'admin' AND active ORDER BY id LIMIT 1")).scalar()
    if admin is not None:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        op.bulk_insert(setup_state, [{"id": 1, "completed_at": now, "via": "upgrade", "admin": admin}])


def downgrade() -> None:
    """Undo this migration."""
    op.drop_table('setup_state')
    op.drop_table('instance_settings')
