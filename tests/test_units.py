"""Unit tests: pure functions with no web layer."""

from __future__ import annotations

import datetime as dt

from engine import auth, content_html, outline, rbac
from engine.queue import backoff_seconds
from engine.spec import add_business_days, default_spec, milestones, region_label, total_hours


def test_roles_and_permissions_separate_duties():
    assert rbac.can(rbac.ADMIN, "users.manage")
    assert not rbac.can(rbac.PM, "users.manage")
    assert rbac.can(rbac.U_LEAD, "gate.client") and not rbac.can(rbac.LXA, "gate.client")
    assert rbac.can(rbac.SME, "gate.val1") and not rbac.can(rbac.ID, "gate.val1")  # accuracy gate is SME-only
    assert rbac.can(rbac.U_REVIEW, "comment") and not rbac.can(rbac.U_REVIEW, "content.edit")
    assert rbac.org_of(rbac.U_REVIEW) == "Client" and rbac.org_of(rbac.SME) == "Magic"
    assert rbac.gate_perm("client", None) == "gate.client" and rbac.gate_perm("validation", 3) == "gate.val3"
    assert rbac.gate_perm("outline", None) == "outline.approve"


def test_every_permission_has_a_label():
    assert set(rbac.PERMS) <= set(rbac.LABELS)


def test_password_hash_and_check():
    h = auth.hash_pw("correct horse battery")
    assert auth.check_pw("correct horse battery", h)
    assert not auth.check_pw("wrong", h)
    assert not auth.check_pw("x", "not-a-hash")


def test_session_cookie_signing_and_versions(app):
    c = auth.make_cookie(7, 3)
    assert auth.read_cookie(c) == (7, 3)
    body, sig = c.rsplit(".", 1)
    assert auth.read_cookie(body + "." + ("0" * len(sig))) is None  # forged signature
    assert auth.read_cookie("garbage") is None


def test_throttle_after_repeated_failures():
    for _ in range(auth.MAX_FAILS):
        auth.record_failure("victim", "10.0.0.9")
    assert auth.throttled("victim", "10.0.0.1")
    auth.clear_failures("victim")
    assert not auth.throttled("victim", "10.0.0.1")


def test_verbs_and_bloom_alignment():
    assert outline.verb_of("Configure a SIEM rule for failed logins") == "Configure"
    assert outline.level_of("Configure") == "Apply"
    assert outline.level_of("Explain") == "Understand"
    skills = [{"skill_id": "S1", "exit_level": "Proficient"}]
    assert outline.alignment(["Apply"], skills) == "aligned"
    assert outline.alignment(["Understand"], skills).startswith("verbs below exit level")
    assert outline.alignment([], skills) == "no objective mapped"


def test_module_html_round_trip_keeps_screens_citations_practice_and_reading():
    c = {
        "screens": [
            {
                "heading": "Intro",
                "blocks": [{"text": "Firewalls filter traffic.", "citations": ["SRC-EXAM"]}],
                "media": {"type": "diagram", "alt": "Packet flow through a firewall"},
            }
        ],
        "practice": [{"prompt": "Name two firewall types."}],
        "reading": ["[SRC-EXAM] Domain 3"],
        "summary": "Key ideas.",
    }
    back = content_html.html_to_module(content_html.module_to_html(c))
    assert back["screens"][0]["heading"] == "Intro"
    assert back["screens"][0]["blocks"][0]["citations"] == ["SRC-EXAM"]
    assert back["screens"][0]["media"]["alt"] == "Packet flow through a firewall"
    assert [p["prompt"] for p in back["practice"]] == ["Name two firewall types."]
    assert back["reading"] == ["[SRC-EXAM] Domain 3"]
    assert back["summary"] == "Key ideas."


def test_item_rows_round_trip():
    c = {
        "items": [
            {
                "item_id": "Q1",
                "skill_id": "S1.1",
                "objective_id": "1.1",
                "stem": "Which port does HTTPS use?",
                "options": [
                    {"id": "A", "text": "80", "correct": False, "rationale": "HTTP"},
                    {"id": "B", "text": "443", "correct": True, "rationale": "TLS"},
                    {"id": "C", "text": "22", "correct": False, "rationale": "SSH"},
                    {"id": "D", "text": "25", "correct": False, "rationale": "SMTP"},
                ],
            }
        ]
    }
    rows = content_html.items_to_rows(c)
    back = content_html.rows_to_items(rows, c, "KC1")
    it = back["items"][0]
    assert it["stem"] == "Which port does HTTPS use?"
    assert [o["id"] for o in it["options"] if o["correct"]] == ["B"]


def test_specification_and_milestones():
    sp = default_spec({"sample": False, "duration_weeks": 4, "weekly_hours": 15, "courses": 4, "start_date": "2026-01-05"})
    assert sp["program"]["duration_weeks"] == 4 and total_hours(sp) == 60
    ms = milestones(sp)
    assert ms[0]["due"] >= "2026-01-05" and len(ms) >= 5
    assert add_business_days(dt.date(2026, 1, 2), 1) == dt.date(2026, 1, 5)  # Friday + 1 business day = Monday
    assert region_label("") == "National (US)" and region_label("va") == "State VA"


def test_retry_backoff_grows_and_caps():
    assert backoff_seconds(1) == 15 and backoff_seconds(2) == 30 and backoff_seconds(20) == 600
