"""methodology profiles: three seeded profiles, Program pin to a profile version, backfill from program type

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-05 06:00:00
"""

from __future__ import annotations

import datetime as dt
import json

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from engine.methodology import SEED, key_for_brief

    op.create_table(
        "methodology_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(length=60), nullable=False),
        sa.Column("version", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("program_type", sa.String(length=40), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("key", "version", name="uq_methodology_profiles_key_version"),
    )
    op.create_index("ix_methodology_profiles_key", "methodology_profiles", ["key"])
    with op.batch_alter_table("programs") as b:
        b.add_column(sa.Column("methodology_profile_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("methodology_profile_version", sa.String(length=20), nullable=True))
    op.create_index("ix_programs_methodology_profile_id", "programs", ["methodology_profile_id"])

    conn = op.get_bind()
    table = sa.table(
        "methodology_profiles", sa.column("key"), sa.column("version"), sa.column("name"), sa.column("program_type"), sa.column("definition", sa.JSON()), sa.column("created_at")
    )
    op.bulk_insert(
        table, [{"key": p["key"], "version": p["version"], "name": p["name"], "program_type": p["program_type"], "definition": p, "created_at": dt.datetime.utcnow()} for p in SEED]
    )
    ids = {k: (i, v) for i, k, v in conn.execute(sa.text("select id, key, version from methodology_profiles"))}
    for pid, brief in conn.execute(sa.text("select id, brief from programs")).fetchall():
        b = brief if isinstance(brief, dict) else json.loads(brief or "{}")
        i, v = ids[key_for_brief(b)]
        conn.execute(sa.text("update programs set methodology_profile_id = :i, methodology_profile_version = :v where id = :p"), {"i": i, "v": v, "p": pid})
        conn.execute(
            sa.text("insert into events (program_id, actor, stage, message, at) values (:p, 'System (migration 0007)', 'define', :m, :t)"),
            {"p": pid, "m": f"Methodology profile backfilled from program type: {key_for_brief(b)} v{v}.", "t": dt.datetime.utcnow()},
        )


def downgrade() -> None:
    op.drop_index("ix_programs_methodology_profile_id", table_name="programs")
    with op.batch_alter_table("programs") as b:
        b.drop_column("methodology_profile_version")
        b.drop_column("methodology_profile_id")
    op.drop_index("ix_methodology_profiles_key", table_name="methodology_profiles")
    op.drop_table("methodology_profiles")
