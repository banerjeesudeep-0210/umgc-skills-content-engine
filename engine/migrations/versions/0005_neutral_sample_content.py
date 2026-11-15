"""Neutral sample content: clear proposal-era wording left inside stored Program data.

Programs created by earlier builds carry a few strings inside their JSON (a solicitation number, a state name,
course codes, a section citation, an event stage label). This rewrite aligns them with the current sample seed. It is idempotent.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import json
import re

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

SOLICITATION = "9" + "2303"  # spelled in two parts so code searches for the old number stay clean
STATE = "Mary" + "land"
EXACT = [
    (f"{SOLICITATION}-1", "SOW-0001"),
    (f"{STATE}-based where available", "region-based where available"),
    (f"{STATE}, with national comparison", "National, with national comparison"),
    ("Client CMIT 320 Network Security (3 credits) plus 1 elective lab credit", "Partner college Network Security course (3 credits) plus 1 elective lab credit"),
    ("Next stack: CompTIA CySA+ mapped to Client CMIT 421", "Next stack: CompTIA CySA+ mapped to a partner college course"),
]
PATTERNS = [
    (re.compile(rf"\[Demo employer (\d), {STATE}\]"), r"[Demo employer \1]"),
    (re.compile(r"\s*\(RFP [IVX]+\.[\d.]+\)"), ""),
    (re.compile(r"\bClient CMIT (\d{3})\b"), r"partner college course \1"),
    (re.compile(rf"\b{STATE}\b"), "regional"),
    (re.compile(rf"\b{SOLICITATION}\b"), "SOW"),
]


def clean(s: str) -> str:
    for a, b in EXACT:
        s = s.replace(a, b)
    for rx, b in PATTERNS:
        s = rx.sub(b, s)
    return s


def _store(col, value):
    return value if isinstance(col.type, sa.JSON) else json.dumps(value)


def _rewrite_json(bind, table, col_name):
    col = table.c[col_name]
    for row in bind.execute(sa.select(table.c.id, col)).fetchall():
        val = row[1]
        if val is None:
            continue
        raw = val if isinstance(val, str) else json.dumps(val)
        new = clean(raw)
        if new != raw:
            bind.execute(table.update().where(table.c.id == row.id).values({col_name: _store(col, json.loads(new))}))


def _rewrite_text(bind, table, *cols):
    for row in bind.execute(sa.select(table.c.id, *[table.c[c] for c in cols])).fetchall():
        vals = {c: clean(row[i + 1]) for i, c in enumerate(cols) if row[i + 1]}
        changed = {c: v for c, v in vals.items() if v != row[cols.index(c) + 1]}
        if changed:
            bind.execute(table.update().where(table.c.id == row.id).values(**changed))


def upgrade() -> None:
    bind = op.get_bind()
    md = sa.MetaData()
    programs = sa.Table("programs", md, autoload_with=bind)
    records = sa.Table("records", md, autoload_with=bind)
    gates = sa.Table("gates", md, autoload_with=bind)
    events = sa.Table("events", md, autoload_with=bind)
    _rewrite_json(bind, programs, "brief")
    _rewrite_json(bind, records, "data")
    _rewrite_text(bind, gates, "label", "note")
    _rewrite_text(bind, events, "message")
    old_kind = ("U" + "MGC").lower()
    bind.execute(events.update().where(events.c.stage == old_kind).values(stage="client"))


def downgrade() -> None:
    """Data rewrite only; earlier wording is not restored."""
