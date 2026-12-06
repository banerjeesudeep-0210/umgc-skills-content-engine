"""llm output cache for repeatable generation

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04 19:30:00
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_cache",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("prompt_id", sa.String(length=60), nullable=True),
        sa.Column("model", sa.String(length=80), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_llm_cache_prompt_id", "llm_cache", ["prompt_id"])


def downgrade() -> None:
    op.drop_index("ix_llm_cache_prompt_id", table_name="llm_cache")
    op.drop_table("llm_cache")
