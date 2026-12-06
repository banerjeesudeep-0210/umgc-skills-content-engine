"""v5 phase 1: methodology profiles are stored, versioned, assigned at creation, backfilled, shown in Setup,
locked at Gate 1 with an audited change, and part of the stored-answer hash. Existing Programs render unchanged."""

from __future__ import annotations

from sqlalchemy import select

from engine import methodology
from engine.clients import llm
from engine.db import Event, Gate, MethodologyProfile, Program, session

CREDIT = {
    "program_type": "credit_course",
    "name": "Network Defense",
    "course_code": "CMIT 320",
    "credits": "3",
    "duration_weeks": "8",
    "weekly_hours": "10",
    "courses": "8",
    "course_outcomes": "Analyze network traffic with Wireshark\nApply access control lists to a network segment",
    "program_outcomes": "Apply security controls to protect networks",
}
WORKFORCE = {
    "name": "Help Desk Pathway",
    "duration_weeks": "8",
    "weekly_hours": "10",
    "courses": "8",
    "occupation": "Computer User Support Specialist",
    "credential": "CompTIA A+",
}


def _pid(r):
    return int(r.headers["location"].split("/p/")[1].split("/")[0].split("?")[0])


def _prof(pid):
    with session() as s:
        p = s.get(Program, pid)
        return p.methodology_profile_id, p.methodology_profile_version, methodology.definition(s, p)["key"]


def test_three_profiles_seeded_and_versioned(app):
    with session() as s:
        methodology.ensure_seeded(s)
        rows = {(r.key, r.version) for r in s.execute(select(MethodologyProfile)).scalars()}
    assert {("noncredit_occupation", "1.0"), ("credit_term", "1.0"), ("credit_cbe", "1.0")} <= rows
    d = methodology.SEED_BY_KEY
    for k in d:
        for f in ("key", "name", "version", "program_type", "entry_anchor", "intake_schema", "design_templates", "checks", "release_checklist", "prompt_pack"):
            assert f in d[k], (k, f)
    assert d["credit_term"]["hours_per_credit_min"] == 42 and d["credit_term"]["hours_per_credit_max"] == 45
    assert d["credit_cbe"]["mastery_threshold_pct"] == 80 and d["credit_cbe"]["workforce_pell"] is False
    assert "Not a direct assessment program" in d["credit_cbe"]["release_note"]
    assert "never eligibility" in d["noncredit_occupation"]["release_note"]


def test_profile_assigned_from_program_type(admin):
    w = _pid(admin.post("/programs/new", data=WORKFORCE, follow_redirects=False))
    c = _pid(admin.post("/programs/new", data=CREDIT, follow_redirects=False))
    b = _pid(admin.post("/programs/new", data=dict(CREDIT, name="Network Defense CBE", competency_based="on"), follow_redirects=False))
    assert _prof(w)[2] == "noncredit_occupation" and _prof(w)[1] == "1.0"
    assert _prof(c)[2] == "credit_term"
    assert _prof(b)[2] == "credit_cbe"


def test_existing_program_renders_unchanged(admin):
    """A Program created with no profile (as before 0007) is backfilled and keeps its workforce labels."""
    pid = _pid(admin.post("/programs/new", data=dict(WORKFORCE, name="Legacy Program"), follow_redirects=False))
    with session() as s:
        p = s.get(Program, pid)
        p.methodology_profile_id, p.methodology_profile_version = None, None
    page = admin.get(f"/p/{pid}/skills")
    assert page.status_code == 200
    assert "Outcomes and skills" not in page.text and "Course outcomes" not in page.text
    assert "Workforce" in page.text
    assert _prof(pid)[2] == "noncredit_occupation"
    with session() as s:
        msgs = [e.message for e in s.execute(select(Event).where(Event.program_id == pid)).scalars()]
    assert any("Methodology profile set" in m for m in msgs)


def test_credit_labels_come_from_profile(admin):
    pid = _pid(admin.post("/programs/new", data=dict(CREDIT, name="Labels Course"), follow_redirects=False))
    page = admin.get(f"/p/{pid}/skills?tab=outcomes")
    assert "Outcomes and skills" in page.text and "Validation and Gate 1 (faculty)" in page.text
    b = _pid(admin.post("/programs/new", data=dict(CREDIT, name="Labels CBE", competency_based="on"), follow_redirects=False))
    assert "Outcomes and competencies" in admin.get(f"/p/{b}/skills?tab=outcomes").text


def test_setup_shows_profile(admin):
    pid = _pid(admin.post("/programs/new", data=dict(CREDIT, name="Setup Course"), follow_redirects=False))
    page = admin.get(f"/p/{pid}/setup?tab=methodology")
    assert page.status_code == 200
    for text in ("Credit, term-based, outcomes-first", "credit_term v1.0", "42 to 45 hours per credit", "Policy 160.00", "Backward Design", "Editable until Gate 1"):
        assert text in page.text, text
    w = _pid(admin.post("/programs/new", data=dict(WORKFORCE, name="Setup Workforce"), follow_redirects=False))
    page = admin.get(f"/p/{w}/setup?tab=methodology")
    assert "Workforce Pell readiness check" in page.text and "Job task analysis (DACUM)" in page.text
    assert "Change the profile" not in page.text  # only one noncredit profile


def test_change_after_gate1_needs_reason_and_is_audited(admin):
    pid = _pid(admin.post("/programs/new", data=dict(CREDIT, name="Lock Course"), follow_redirects=False))
    admin.post(f"/p/{pid}/setup/methodology", data={"profile": "credit_cbe"})
    assert _prof(pid)[2] == "credit_cbe"  # before Gate 1: free change
    admin.post(f"/p/{pid}/setup/methodology", data={"profile": "noncredit_occupation"})
    assert _prof(pid)[2] == "credit_cbe"  # never across program types
    with session() as s:
        g = s.execute(select(Gate).where(Gate.program_id == pid, Gate.gate_key == "client.skills_map")).scalars().first()
        if g is None:
            g = Gate(program_id=pid, gate_key="client.skills_map", kind="client", label="Gate 1", owner_role="x")
            s.add(g)
        g.status = "approved"
    assert "Locked at Gate 1" in admin.get(f"/p/{pid}/setup?tab=methodology").text
    admin.post(f"/p/{pid}/setup/methodology", data={"profile": "credit_term"})
    assert _prof(pid)[2] == "credit_cbe"  # no reason, no change
    admin.post(f"/p/{pid}/setup/methodology", data={"profile": "credit_term", "reason": "Faculty chose a term schedule"})
    assert _prof(pid)[2] == "credit_term"
    with session() as s:
        msgs = [e.message for e in s.execute(select(Event).where(Event.program_id == pid)).scalars()]
        p = s.get(Program, pid)
        assert p.brief["credit"]["competency_based"] is False
    assert any("after the Gate 1 lock. Reason: Faculty chose a term schedule" in m for m in msgs)


def test_cache_key_includes_profile_version():
    a = llm.cache_key("design.blueprint", "sys", "user", 100, True, "credit_term@1.0|credit_term@1.0")
    b = llm.cache_key("design.blueprint", "sys", "user", 100, True, "credit_term@1.1|credit_term@1.0")
    c = llm.cache_key("design.blueprint", "sys", "user", 100, True, "credit_term@1.0|credit_term@1.0")
    assert a != b and a == c


def test_pack_of_reads_program(admin):
    pid = _pid(admin.post("/programs/new", data=dict(CREDIT, name="Pack Course"), follow_redirects=False))
    assert llm.pack_of(pid) == "credit_term@1.0|credit_term@1.0"
    assert llm.pack_of(None) == ""


def test_backfill_rule():
    assert methodology.key_for_brief({}) == "noncredit_occupation"
    assert methodology.key_for_brief({"program_type": "workforce", "credit": {"competency_based": True}}) == "noncredit_occupation"
    assert methodology.key_for_brief({"program_type": "credit_course"}) == "credit_term"
    assert methodology.key_for_brief({"program_type": "credit_program", "credit": {"competency_based": True}}) == "credit_cbe"
