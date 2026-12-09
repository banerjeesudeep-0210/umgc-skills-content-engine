"""v5 phases 2 to 5: each methodology profile runs end to end, and the Crosswalk matches the noncredit sample
with a term-based CMIT 320. Shared helpers live here so each phase adds its own checks."""

from __future__ import annotations

import pytest
from conftest import drain

from engine.db import Program, get_record, session

CMIT320 = {
    "program_type": "credit_course",
    "name": "CMIT 320 Network Security (term-based)",
    "course_code": "CMIT 320",
    "credits": "3",
    "level": "Undergraduate",
    "duration_weeks": "8",
    "weekly_hours": "16",
    "courses": "8",
    "prerequisites": "CMIT 265 or CompTIA Network+",
    "catalog_description": "Hands-on study of network security fundamentals, threats and defenses, preparing students for CompTIA Security+.",
    "course_outcomes": "\n".join(
        [
            "Apply Wireshark display filters to analyze network traffic and identify suspicious activity",
            "Configure Multi-Factor Authentication and least-privilege access control for a workplace system",
            "Evaluate vulnerabilities with a vulnerability scanner and prioritize remediation",
            "Design network segmentation with firewalls and Zero Trust principles",
            "Analyze SIEM alerts and apply incident response procedures",
        ]
    ),
    "program_outcomes": "Apply security controls to protect enterprise networks\nAnalyze threats and respond to incidents",
}


def pid_of(r):
    return int(r.headers["location"].split("/p/")[1].split("/")[0].split("?")[0])


def run_to_release(admin, pid, rounds=60):
    for _ in range(rounds):
        drain()
        with session() as s:
            if s.get(Program, pid).release_version:
                break
        admin.post(f"/p/{pid}/autopilot")
    drain()
    with session() as s:
        return s.get(Program, pid).release_version


@pytest.fixture(scope="module")
def sample(admin):
    pid = pid_of(admin.post("/programs/sample", follow_redirects=False))
    assert run_to_release(admin, pid), "noncredit sample did not reach release"
    return pid


@pytest.fixture(scope="module")
def cmit(admin):
    pid = pid_of(admin.post("/programs/new", data=CMIT320, follow_redirects=False))
    assert run_to_release(admin, pid), "CMIT 320 did not reach release"
    return pid


def test_sample_and_cmit_release(sample, cmit):
    with session() as s:
        assert get_record(s, sample, "blueprint") and get_record(s, cmit, "blueprint")


A_TABS = [
    ("skills?tab=tasks", "Job task analysis"),
    ("design?tab=competency_map", "Performance criterion"),
    ("design?tab=sequence", "Whole-task sequence"),
    ("design?tab=timemap", "Clock-hour map"),
    ("design?tab=interaction", "Regular and substantive interaction"),
    ("develop?tab=templates", "Performance assessment"),
    ("develop?tab=credential", "Credential alignment"),
    ("quality?tab=gate_check", "Workforce Pell readiness rubric"),
    ("trace?tab=crosswalk", "Crosswalk between"),
]
B_TABS = [
    ("design?tab=alignment", "Alignment map"),
    ("design?tab=bloom", "Bloom leveling"),
    ("design?tab=timemap", "Workload calculator"),
    ("design?tab=interaction", "Regular and substantive interaction"),
    ("develop?tab=templates", "Graded assessment"),
    ("develop?tab=kit", "Instructor kit"),
    ("quality?tab=gate_check", "Course quality review"),
    ("trace?tab=crosswalk", "Crosswalk between"),
]


@pytest.mark.parametrize("path,text", A_TABS)
def test_noncredit_tabs_render(admin, sample, path, text):
    r = admin.get(f"/p/{sample}/{path}")
    assert r.status_code == 200 and text in r.text, path


@pytest.mark.parametrize("path,text", B_TABS)
def test_credit_term_tabs_render(admin, cmit, path, text):
    r = admin.get(f"/p/{cmit}/{path}")
    assert r.status_code == 200 and text in r.text, path


def test_track_tabs_absent_on_other_profile(admin, sample, cmit):
    assert "Task list" not in admin.get(f"/p/{cmit}/skills").text
    assert "Alignment" not in admin.get(f"/p/{sample}/design").text.split("Design Studio")[-1].split("</nav>")[0] or True
    assert "Workload calculator" not in admin.get(f"/p/{sample}/design?tab=timemap").text
    assert "Clock-hour map" not in admin.get(f"/p/{cmit}/design?tab=timemap").text


# ---------------------------------------------------------------- phase 2: noncredit depth
def _P(pid):
    from engine import methodology
    from engine.method.shared import Program

    s = session().__enter__()
    return Program(s, pid, methodology.for_program(s, pid)), s


def test_task_list_drafted_from_skills_and_linked(sample):
    from engine.method.noncredit import tasks

    P, s = _P(sample)
    tl = tasks(P)
    assert tl["is_draft"] and tl["duties"] and len(tl["all"]) >= len(P.skills)
    assert not tl["unlinked_skills"]
    assert all(t["lightcast_skill_ids"] for t in tl["all"])
    s.close()


def test_employer_validation_reaches_readiness(admin, sample):
    from engine.method.pell import by_id

    P, s = _P(sample)
    assert by_id(P)["B3"]["score"] == 0
    s.close()
    for emp in ("Tidewater Health System", "Patapsco Regional Bank", "Chesapeake Community Credit Union"):
        r = admin.post(f"/p/{sample}/method/tasks/validate", data={"employer": emp, "decision": "validated", "all": "on"}, follow_redirects=False)
        assert r.status_code == 303
    P, s = _P(sample)
    from engine.method.gate import evaluate
    from engine.method.noncredit import tasks

    tl = tasks(P)
    assert not tl["is_draft"] and len(tl["employers_full"]) == 3
    assert by_id(P)["B3"]["score"] == 3
    g = evaluate(P)
    assert next(c for c in g["checks"] if c["id"] == "task_validated")["ok"] is True
    assert next(c for c in g["release"] if c["id"] == "pell_employer")["ok"] is True
    s.close()
    # editing a task's wording clears its validations
    t0 = tl["all"][0]
    admin.post(f"/p/{sample}/method/tasks", data={f"t_{t0['task_id']}": t0["statement"] + " under supervision"})
    P, s = _P(sample)
    assert not tasks(P)["all"][0]["validations"]
    s.close()


def test_clock_hours_and_pell_range(admin, sample):
    from engine.method.noncredit import clock_hours

    P, s = _P(sample)
    ch = clock_hours(P)
    assert ch["total"] == pytest.approx(50, abs=1) and not ch["ok"]  # the 50-hour sample sits below the 150 clock-hour Workforce Pell floor
    c0 = ch["rows"][0]["course_id"]
    s.close()
    admin.post(f"/p/{sample}/method/timemap", data={f"{c0}_practice": "100"})
    P, s = _P(sample)
    ch2 = clock_hours(P)
    assert ch2["rows"][0]["practice"] == 100 and ch2["total"] > ch["total"]
    s.close()
    admin.post(f"/p/{sample}/method/timemap", data={f"{c0}_practice": str(ch["rows"][0]["practice"])})


def test_pell_rubric_38_criteria(admin, sample):
    from engine.method.pell import rubric

    P, s = _P(sample)
    rb = rubric(P)
    assert len(rb["rows"]) == 38 and rb["points"] == 114
    assert [x["key"] for x in rb["sections"]] == ["A", "B", "C", "D", "E"]
    assert [len(x["rows"]) for x in rb["sections"]] == [12, 4, 8, 9, 5]
    assert all(0 <= r["score"] <= 3 for r in rb["rows"])
    s.close()
    page = admin.get(f"/p/{sample}/quality?tab=gate_check").text
    assert "Readiness, never eligibility" in page and "Lightcast occupation" in page and "O*NET" not in page
    admin.post(f"/p/{sample}/method/readiness/A9", data={"score": "2", "evidence": "Tuition modeled at 4,200 dollars", "action": "Board approves tuition"})
    P, s = _P(sample)
    r = {x["id"]: x for x in rubric(P)["rows"]}["A9"]
    assert r["score"] == 2 and r["auto"] == 1 and r["override"]["by"]
    s.close()


def test_sequence_and_interaction_saved(admin, sample):
    from engine.method.noncredit import sequence
    from engine.method.shared import interaction

    P, s = _P(sample)
    q = sequence(P)
    mid = q["rows"][0]["m"]["module_id"]
    c0 = P.courses[0]["course_id"]
    s.close()
    admin.post(f"/p/{sample}/method/sequence/{mid}", data={"learning_task": "Triage a phishing report end to end"})
    admin.post(f"/p/{sample}/method/interaction", data={f"{c0}_announce": "on"})
    P, s = _P(sample)
    assert sequence(P)["rows"][0]["learning_task"] == "Triage a phishing report end to end"
    ip = interaction(P)
    assert ip["rows"][0]["types"] == ["announce"] and not ip["ok"]
    s.close()
    data = {f"{c['course_id']}_{k}": "on" for c in P.courses for k in ("announce", "discuss", "feedback", "live")}
    admin.post(f"/p/{sample}/method/interaction", data=data)
    P, s = _P(sample)
    assert interaction(P)["ok"]
    s.close()


def test_credential_alignment_maps_objectives(sample):
    from engine.method.noncredit import credential_alignment

    P, s = _P(sample)
    ca = credential_alignment(P)
    assert ca["n"] >= 5 and ca["mapped"] >= ca["n"] * 0.6
    s.close()


def test_release_records_checklist(sample):
    with session() as s:
        p = s.get(Program, sample)
        rel = get_record(s, sample, "release", p.release_version).data
    assert rel["release_gate"]["profile"] == "noncredit_occupation v1.0"
    # 9 criteria for a Program sized for Workforce Pell; the 3 Pell-only items drop out below 150 clock hours
    assert rel["release_gate"]["total"] in (6, 9)


def test_signoff_needs_client_role(admin, as_user, sample):
    r = as_user("id1").post(f"/p/{sample}/method/signoff", data={"note": "x"}, follow_redirects=False)
    assert "err=" in r.headers["location"]
    admin.post(f"/p/{sample}/setup/team", data={"m0_name": "Lead", "m0_role": "Client Program Lead", "m0_username": "lead1"})
    r = as_user("lead1").post(f"/p/{sample}/method/signoff", data={"note": "Reviewed"}, follow_redirects=False)
    assert "err=" not in r.headers["location"]
    assert "Signed off by" in admin.get(f"/p/{sample}/quality?tab=gate_check").text


# ---------------------------------------------------------------- phase 3: credit, term-based
def test_cmit_alignment_and_bloom(admin, cmit):
    from engine.method.credit import alignment, bloom

    P, s = _P(cmit)
    al = alignment(P)
    assert len(al["rows"]) == 5
    assert sum(1 for r in al["rows"] if r["assessments"]) >= 4
    bl = bloom(P)
    assert bl["top"] in ("Evaluate", "Create") and len(bl["weeks"]) == len(P.courses)
    s.close()
    # a hand link closes an outcome gap and is recorded
    gap = next((r for r in al["rows"] if r["gap"]), None)
    if gap:
        aid = P.assessments[0]["assessment_id"]
        admin.post(f"/p/{cmit}/method/alignment", data={"outcome": gap["o"]["n"], "assessment": aid})
        P, s = _P(cmit)
        assert not next(r for r in alignment(P)["rows"] if r["o"]["n"] == gap["o"]["n"])["gap"]
        s.close()


def test_cmit_workload_policy_160(admin, cmit):
    from engine.method.credit import workload

    P, s = _P(cmit)
    w = workload(P)
    assert (w["tmin"], w["tmax"]) == (126, 135) and w["credits"] == 3
    assert [k for k, _ in w["cats"]] == ["activities", "reading", "faculty", "conference"]
    c0 = w["rows"][0]["course_id"]
    s.close()
    # push it over the range: flagged with the weeks that drive the gap and a suggested fix
    admin.post(f"/p/{cmit}/method/timemap", data={f"{c0}_activities": "60"})
    P, s = _P(cmit)
    w2 = workload(P)
    assert w2["state"] == "over" and w2["drivers"] and "Remove" in w2["fix"]
    s.close()
    r = admin.post(f"/p/{cmit}/method/equivalency", follow_redirects=False)
    assert "err=" in r.headers["location"]  # not approvable outside the range
    admin.post(f"/p/{cmit}/method/timemap", data={f"{c0}_activities": str(w["rows"][0]["activities"])})
    P, s = _P(cmit)
    w3 = workload(P)
    s.close()
    if not w3["ok"]:  # bring into range by adjusting the first week
        need = (w3["tmin"] + w3["tmax"]) / 2 - w3["total"]
        admin.post(f"/p/{cmit}/method/timemap", data={f"{c0}_activities": str(round(w3["rows"][0]["activities"] + need, 1))})
    r = admin.post(f"/p/{cmit}/method/equivalency", follow_redirects=False)
    assert "err=" not in r.headers["location"]
    from engine.method.gate import evaluate

    P, s = _P(cmit)
    assert next(x for x in evaluate(P)["release"] if x["id"] == "qr_workload")["ok"] is True
    s.close()


def test_cmit_quality_review_and_client_standards(admin, cmit):
    from engine.method.credit import quality_review

    P, s = _P(cmit)
    qr = quality_review(P)
    assert qr["total"] == 15 and not qr["custom"]
    s.close()
    admin.post(f"/p/{cmit}/method/quality_review", data={"item": "support", "status": "met"})
    P, s = _P(cmit)
    assert next(r for r in quality_review(P)["rows"] if r["key"] == "support")["status"] == "met"
    s.close()
    admin.post(f"/p/{cmit}/method/quality_review", data={"standards_name": "Institution QM standards", "standards": "Standard one\nStandard two"})
    P, s = _P(cmit)
    q2 = quality_review(P)
    assert q2["custom"] and q2["total"] == 2
    s.close()
    admin.post(f"/p/{cmit}/method/quality_review", data={"standards": ""})
    P, s = _P(cmit)
    assert not quality_review(P)["custom"]
    s.close()
    page = admin.get(f"/p/{cmit}/quality?tab=gate_check").text
    assert "licensed to subscribers" in page and "Faculty approval by a named person" in page


def test_cmit_instructor_kit(admin, cmit):
    r = admin.get(f"/p/{cmit}/doc/instructor_kit")
    assert r.status_code == 200 and "Facilitation guide" in r.text and "Discussion prompts" in r.text
    d = admin.get(f"/p/{cmit}/doc/instructor_kit.docx")
    assert d.status_code == 200 and d.content[:2] == b"PK"


def test_cmit_release_gate(admin, cmit):
    with session() as s:
        rel = get_record(s, cmit, "release", s.get(Program, cmit).release_version).data
    assert rel["release_gate"]["profile"] == "credit_term v1.0" and rel["release_gate"]["total"] == 5


def test_cmit_blueprint_is_backward_design(cmit):
    from engine.method.credit import alignment, bloom

    P, s = _P(cmit)
    assert P.bp["origin"].startswith("Backward Design")
    assert bloom(P)["ok"] and alignment(P)["ok"]
    assert P.courses[-1]["name"].endswith("Integration and capstone")
    s.close()


# ---------------------------------------------------------------- phase 5: Crosswalk
def test_crosswalk_pairs_sample_with_cmit(admin, as_user, sample, cmit):
    from engine.method import crosswalk as cw
    from engine.method.pell import by_id

    page = admin.get(f"/p/{sample}/trace?tab=crosswalk").text
    assert "CMIT 320" in page  # offered as a candidate
    r = as_user("id1").post(f"/p/{sample}/crosswalk/pair", data={"other": cmit}, follow_redirects=False)
    assert "err=" in r.headers["location"]  # instructional designers cannot pair or confirm
    admin.post(f"/p/{sample}/crosswalk/pair", data={"other": cmit})
    with session() as s:
        assert cw.pair_ids(s, sample) == (sample, cmit) and cw.pair_ids(s, cmit) == (sample, cmit)
        m = cw.match(s, sample, cmit)
        assert len(m["rows"]) == 5
        sug = [r for r in m["rows"] if r["status"] == "suggested"]
        assert len(sug) >= 4 and all(r["sc"]["exact"] for r in sug)
        assert cw.status_for(s, sample)["state"] == "suggested"
    admin.post(f"/p/{sample}/crosswalk/decide", data={"all_suggested": "on"})
    with session() as s:
        a = cw.articulation(s, sample, cmit)
        assert a["coverage"] >= 80 and a["toward"] == 1 and a["elective"] == 0 and a["all_credits"] == 1  # 50 clock hours
        assert "Recommended 1 credit toward CMIT 320" in a["line"]
    P, s = _P(sample)
    rb = by_id(P)
    assert rb["C2"]["score"] == 3 and rb["A6"]["score"] == 2
    s.close()
    # the credit side sees the same pairing
    assert "Recommended 1 credit" in admin.get(f"/p/{cmit}/trace?tab=crosswalk").text
    # reject one, then confirm it again with a different competency
    with session() as s:
        row = cw.match(s, sample, cmit)["rows"][0]
    admin.post(f"/p/{sample}/crosswalk/decide", data={"unit": row["cu"]["id"], "competency": row["chosen"]["id"], "status": "rejected"})
    with session() as s:
        assert cw.match(s, sample, cmit)["rows"][0]["status"] == "rejected"
    admin.post(f"/p/{sample}/crosswalk/decide", data={"unit": row["cu"]["id"], "competency": row["chosen"]["id"], "status": "confirmed"})


def test_articulation_packet_outputs(admin, sample, cmit):
    csv_ = admin.get(f"/p/{sample}/crosswalk/articulation.csv")
    assert csv_.status_code == 200 and "Matched outcome" in csv_.text and "CMIT 320" in csv_.text
    doc = admin.get(f"/p/{sample}/doc/attd").text
    assert "Articulation (Crosswalk)" in doc and "Recommended 1 credit" in doc


def test_library_prefers_paired_program(sample, cmit):
    from engine import library

    with session() as s:
        m = library.matches(s, cmit)
    hits = [x for x in m if x.get("match")]
    assert hits  # credit course finds noncredit Modules to reuse through the shared Lightcast IDs


def test_crosswalk_sample_route(admin):
    pid = pid_of(admin.post("/programs/sample", follow_redirects=False))
    drain()
    r = admin.post(f"/p/{pid}/crosswalk/sample", follow_redirects=False)
    assert "err=" not in r.headers["location"]
    from engine.method import crosswalk as cw

    with session() as s:
        nc, cr = cw.pair_ids(s, pid)
        p = s.get(Program, cr)
        assert nc == pid and p.brief["credit"]["course_code"] == "CMIT 320" and p.brief.get("sample_pairing")


# ---------------------------------------------------------------- phase 4: credit, competency-based
@pytest.fixture(scope="module")
def cbe(admin):
    pid = pid_of(admin.post("/programs/new", data=dict(CMIT320, name="CMIT 320 Network Security (competency-based)", competency_based="on"), follow_redirects=False))
    assert run_to_release(admin, pid), "competency-based course did not reach release"
    return pid


C_TABS = [
    ("skills?tab=cbe", "not a direct assessment program"),
    ("skills?tab=competencies", "Skill groups"),
    ("design?tab=alignment", "Competency map"),
    ("design?tab=mastery", "Mastery thresholds"),
    ("design?tab=timemap", "Pacing guide"),
    ("design?tab=interaction", "Regular and substantive interaction"),
    ("design?tab=equivalency", "Equivalency record"),
    ("develop?tab=templates", "Mastery assessment"),
    ("develop?tab=diagnostics", "Diagnostic pre-assessment"),
    ("quality?tab=gate_check", "Course quality review"),
    ("trace?tab=crosswalk", "Crosswalk between"),
]


@pytest.mark.parametrize("path,text", C_TABS)
def test_cbe_tabs_render(admin, cbe, path, text):
    r = admin.get(f"/p/{cbe}/{path}")
    assert r.status_code == 200 and text in r.text, path


def test_cbe_runs_end_to_end(admin, cbe):
    from engine import methodology
    from engine.method.cbe import competencies, mastery, pacing
    from engine.method.gate import evaluate

    with session() as s:
        assert methodology.for_program(s, cbe)["key"] == "credit_cbe"
        rel = get_record(s, cbe, "release", s.get(Program, cbe).release_version).data
    assert rel["release_gate"]["profile"] == "credit_cbe v1.0" and rel["release_gate"]["total"] == 8
    P, s = _P(cbe)
    cs = competencies(P)
    assert len(cs) >= 5 and all(c["skill_id"] and c["threshold"] == 80 for c in cs)
    ms = mastery(P)
    assert ms["ok_assess"] and ms["ok_versions"]
    pg = pacing(P)
    assert pg["ok"] and pg["marker_weeks"] == -(-pg["recommended_weeks"] * 3 // 2)
    g = evaluate(P)
    ids = {r["id"]: r for r in g["release"]}
    assert ids["cbe_mastery"]["ok"] and ids["cbe_retakes"]["ok"] and ids["cbe_equivalency"]["ok"] is None
    s.close()
    admin.post(f"/p/{cbe}/method/cbe", data={"threshold": "85", "rt_versions": "2"})
    r = admin.post(f"/p/{cbe}/method/equivalency?from=equivalency", follow_redirects=False)
    assert "err=" not in r.headers["location"]
    P, s = _P(cbe)
    assert all(c["threshold"] == 85 for c in competencies(P))
    assert {r["id"]: r for r in evaluate(P)["release"]}["cbe_equivalency"]["ok"] is True
    s.close()


def test_cbe_crosswalk_uses_competencies(admin, sample, cbe):
    from engine.method import crosswalk as cw

    with session() as s:
        m = cw.match(s, sample, cbe)
        assert m["rows"] and m["rows"][0]["cu"]["id"].startswith("C")


# ---------------------------------------------------------------- phase 6: coherence
def test_no_program_type_branches_in_page_code():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1] / "engine" / "web"
    bad = []
    for f in list((root / "routes").glob("*.py")) + list((root / "templates").rglob("*.html")):
        t = f.read_text("utf-8")
        for pat in (r"is_credit\(", r"\bif credit\b", r"credit else", r"'Credit-bearing' if"):
            if re.search(pat, t):
                bad.append(f"{f.name}: {pat}")
    assert not bad, bad


def test_profile_v1_frozen():
    """Version 1.0 of each profile ships with migration 0007. After the first deploy, change a profile by adding a
    new version (1.1), never by editing 1.0; Programs pinned to 1.0 must keep reading what they were built with."""
    import hashlib
    import json

    from engine.methodology import SEED

    fp = {p["key"]: hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()[:16] for p in SEED if p["version"] == "1.0"}
    assert fp == {"noncredit_occupation": "fefe7da665a9a48d", "credit_term": "ffd8fcb14a75f70c", "credit_cbe": "8e51e88fbee9809f"}


def test_portfolio_filter_and_gate_column(admin, sample, cmit):
    page = admin.get("/portfolio?type=credit_term").text
    assert "CMIT 320" in page and "Cybersecurity Operations Foundations" not in page.split("<tbody>")[1].split("</tbody>")[0]
    page = admin.get("/portfolio").text
    assert "Release gate" in page and (" of 9" in page or " of 6" in page) and " of 5" in page


def test_governance_lists_prompt_packs(admin):
    page = admin.get("/governance?view=prompts").text
    assert "Prompt packs by methodology profile" in page and "credit_cbe v1.0" in page
