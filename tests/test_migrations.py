"""Schema migrations: a fresh database reaches head; a database from an earlier build is stamped and its stored
client-specific identifiers are rewritten."""

from __future__ import annotations

import json

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from engine import config
from engine.db import init_db

OLD = "U" + "MGC"


def test_fresh_database_reaches_head(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    init_db(eng)
    init_db(eng)  # idempotent
    names = set(inspect(eng).get_table_names())
    assert {"programs", "records", "jobs", "gates", "users", "program_members", "alembic_version"} <= names
    with eng.connect() as c:
        head = c.execute(text("select version_num from alembic_version")).scalar()
    assert head == "0007"


def test_legacy_database_is_upgraded_and_rewritten(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    cfg = Config()
    cfg.set_main_option("script_location", str(config.ROOT / "migrations"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0001")
    with eng.begin() as c:
        c.execute(text("drop table alembic_version"))  # an earlier build created tables without migration history
        c.execute(
            text("insert into programs (id, name, brief, stage, status) values (1, 'P', :b, 'define', :st)"),
            {"b": json.dumps({"sources": [{"id": f"SRC-{OLD}"}]}), "st": f"awaiting {OLD}"},
        )
        c.execute(
            text("insert into gates (program_id, gate_key, label, kind, owner_role, status) values (1, :k, :l, :kind, :o, 'pending')"),
            {"k": f"{OLD.lower()}.skills_map", "l": f"Gate 1: {OLD} approves", "kind": OLD.lower(), "o": f"{OLD} Program Lead"},
        )
        c.execute(text("insert into users (username, name, role, active, must_change) values ('r', 'R', :r, 1, 0)"), {"r": f"{OLD} Reviewer"})
        c.execute(
            text("insert into records (program_id, kind, key, status, version, data) values (1, 'deliverable', '6.1.1', '', 1, :d)"),
            {"d": json.dumps({"code": "6.1.1", "note": f"sent to {OLD}"})},
        )
        c.execute(
            text("insert into records (program_id, kind, key, status, version, data) values (1, 'skills_map', 'main', '', 1, :d)"),
            {"d": json.dumps({"skills": [{"unique_postings_md": 5}], "demand_total_md": 9})},
        )
    init_db(eng)
    with eng.connect() as c:
        assert c.execute(text("select version_num from alembic_version")).scalar() == "0007"
        g = c.execute(text("select gate_key, kind, owner_role, label from gates")).one()
        assert g == ("client.skills_map", "client", "Client Program Lead", "Gate 1: Client approves")
        assert c.execute(text("select role from users")).scalar() == "Client Reviewer"
        assert c.execute(text("select key from records where kind='deliverable'")).scalar() == "D1.1"
        sm = c.execute(text("select data from records where kind='skills_map'")).scalar()
        assert "unique_postings_region" in sm and "demand_total_region" in sm
        dump = " ".join(str(r) for r in c.execute(text("select data from records")).all())
        assert OLD not in dump and OLD not in c.execute(text("select brief || status from programs")).scalar()
        # 0007: the legacy Program is backfilled to the noncredit profile and the backfill is logged
        keys = {r[0] for r in c.execute(text("select key from methodology_profiles"))}
        assert keys == {"noncredit_occupation", "credit_term", "credit_cbe"}
        row = c.execute(text("select m.key, p.methodology_profile_version from programs p join methodology_profiles m on m.id = p.methodology_profile_id")).one()
        assert row == ("noncredit_occupation", "1.0")
        assert "backfilled" in c.execute(text("select message from events where program_id = 1")).scalar()


def test_sample_content_rewrite_is_neutral_and_idempotent():
    import importlib.util

    spec = importlib.util.spec_from_file_location("m0005", config.ROOT / "migrations" / "versions" / "0005_neutral_sample_content.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    state, sol = "Mary" + "land", "9" + "2303"
    raw = json.dumps(
        {
            "task_order": {"number": f"{sol}-1", "modality": "Online, asynchronous, self-paced (RFP II.5.8)"},
            "geography": f"{state}, with national comparison",
            "employers": [f"[Demo employer 1, {state}]"],
            "gate": f"three employers, {state}-based where available",
            "credential": "Client CMIT 320 Network Security (3 credits) plus 1 elective lab credit",
        }
    )
    out = m.clean(raw)
    assert state not in out and sol not in out and "RFP" not in out and "CMIT" not in out
    assert "SOW-0001" in out and 'Online, asynchronous, self-paced"' in out and "[Demo employer 1]" in out
    assert m.clean(out) == out
