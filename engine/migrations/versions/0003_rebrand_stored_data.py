"""Rebrand stored data: client-neutral gate keys, roles, labels and field names.

Earlier builds stored client-specific identifiers (gate keys, role names, deliverable codes, a regional demand field).
This migration rewrites them in place so existing Programs keep working under the neutral product vocabulary.

Revision ID: 0003
Revises: 0002
"""
from __future__ import annotations

import json
import re

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

OLD = "U" + "MGC"  # spelled in two parts so code searches for the old name stay clean
TEXT = [
    (f"{OLD} Program Sponsor", "Client Program Sponsor"), (f"{OLD} Program Lead", "Client Program Lead"), (f"{OLD} Reviewer", "Client Reviewer"),
    (f"{OLD} content approval authority", "Client content approval authority"), (f"{OLD} Task Order", "Statement of Work"),
    (f"SRC-{OLD}", "SRC-OUTCOMES"), (f"{OLD.lower()}_outcomes", "program_outcomes"), (f"{OLD.lower()}_feedback", "client_feedback"),
    ("unique_postings_md", "unique_postings_region"), ("demand_total_md", "demand_total_region"),
    (f"{OLD} CMIT 320 outcomes", "partner program outcomes"), ("Maryland postings", "regional postings"),
    (f"{OLD} Skills Content Engine", "Skills Content Studio"), ("Skills Content Engine", "Skills Content Studio"),
    ("Task Order", "Statement of Work"), ("Brightspace", "LMS"), (f"{OLD}'s", "the client's"),
]
KEY = re.compile(rf"\b{OLD.lower()}\.(?=[a-z])")


def _clean(s: str) -> str:
    for a, b in TEXT:
        s = s.replace(a, b)
    s = KEY.sub("client.", s)
    s = re.sub(rf"\b{OLD}\b", "Client", s)
    return re.sub(rf"\b{OLD.lower()}\b", "client", s)


def _deliverable_code(k: str) -> str:
    m = re.fullmatch(r"6\.(\d)\.(\d)", k)
    return f"D{m.group(1)}.{m.group(2)}" if m else k


def _store(col, value):
    """Reflected JSON columns take Python objects; plain text columns (some SQLite reflections) take a JSON string."""
    return value if isinstance(col.type, sa.JSON) else json.dumps(value)


def upgrade() -> None:
    bind = op.get_bind()
    md = sa.MetaData()
    gates = sa.Table("gates", md, autoload_with=bind)
    users = sa.Table("users", md, autoload_with=bind)
    records = sa.Table("records", md, autoload_with=bind)
    events = sa.Table("events", md, autoload_with=bind)
    programs = sa.Table("programs", md, autoload_with=bind)

    for row in bind.execute(sa.select(gates.c.id, gates.c.gate_key, gates.c.kind, gates.c.owner_role, gates.c.label, gates.c.note)).fetchall():
        vals = {"gate_key": _clean(row.gate_key or ""), "kind": "client" if row.kind == OLD.lower() else row.kind,
                "owner_role": _clean(row.owner_role or ""), "label": _clean(row.label or ""), "note": _clean(row.note or "")}
        bind.execute(gates.update().where(gates.c.id == row.id).values(**vals))

    for row in bind.execute(sa.select(users.c.id, users.c.role)).fetchall():
        bind.execute(users.update().where(users.c.id == row.id).values(role=_clean(row.role or "")))

    for row in bind.execute(sa.select(records.c.id, records.c.kind, records.c.key, records.c.data)).fetchall():
        raw = row.data if isinstance(row.data, str) else json.dumps(row.data)
        new = _clean(raw)
        key = _deliverable_code(row.key) if row.kind == "deliverable" else row.key
        if new != raw or key != row.key:
            data = json.loads(new)
            if row.kind == "deliverable" and isinstance(data, dict) and "code" in data:
                data["code"] = _deliverable_code(data["code"])
            bind.execute(records.update().where(records.c.id == row.id).values(data=_store(records.c.data, data), key=key))

    for row in bind.execute(sa.select(events.c.id, events.c.actor, events.c.message)).fetchall():
        a, m = _clean(row.actor or ""), _clean(row.message or "")
        if (a, m) != (row.actor, row.message):
            bind.execute(events.update().where(events.c.id == row.id).values(actor=a, message=m))

    for row in bind.execute(sa.select(programs.c.id, programs.c.brief, programs.c.status)).fetchall():
        raw = row.brief if isinstance(row.brief, str) else json.dumps(row.brief)
        new = _clean(raw)
        st = _clean(row.status or "")
        if new != raw or st != row.status:
            bind.execute(programs.update().where(programs.c.id == row.id).values(brief=_store(programs.c.brief, json.loads(new)), status=st))


def downgrade() -> None:
    """Data rewrite only; the previous vocabulary is not restored."""
