"""The notes table (and adopting the one template 0.1.0 created).

Revision ID: 0001
Revises:
Create Date: 2026-12-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def create_notes() -> None:
    """The notes table as the models declare it."""
    op.create_table(
        "notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.Text(), nullable=False),
        sqlite_autoincrement=True,
    )


def upgrade() -> None:
    """Create the notes table, or rebuild the one a template 0.1.0 database has into the same shape.

    0.1.0 made the table with plain SQL (``id`` without ``NOT NULL``, ``created_at`` defaulted by SQLite). Its rows
    and its AUTOINCREMENT counter are copied, so ids of deleted notes are still never reused.
    """
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("notes"):
        create_notes()
        return
    if bind.dialect.name != "sqlite":  # only template 0.1.0's SQLite databases predate migrations
        return
    op.rename_table("notes", "notes_0_1_0")
    create_notes()
    op.execute("INSERT INTO notes (id, title, body, created_at) "
               "SELECT id, title, body, created_at FROM notes_0_1_0")
    op.execute("UPDATE sqlite_sequence SET seq = (SELECT seq FROM sqlite_sequence WHERE name = 'notes_0_1_0') "
               "WHERE name = 'notes' AND EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'notes_0_1_0')")
    op.drop_table("notes_0_1_0")


def downgrade() -> None:
    """Drop the notes table."""
    op.drop_table("notes")
