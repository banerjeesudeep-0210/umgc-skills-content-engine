"""The features added for insights, reuse, catalog, maintenance, credit intake and repeatable AI output."""

from __future__ import annotations

import csv
import io
import json
import sys
import types

import pytest
from conftest import drain

from engine import analytics, library
from engine.db import Program, get_record, list_records, session

INPUT = {
    "duration_weeks": "2",
    "weekly_hours": "10",
    "courses": "2",
    "occupation": "Network Support Specialist",
    "credential": "CompTIA Network+",
    "src1_title": "Exam objectives",
    "src1": "Configure TCP/IP, DHCP and DNS. Troubleshoot connectivity with Wireshark. Explain subnetting and VLANs. Configure firewalls and access control lists.",
}


def _make(admin, name, release=True):
    r = admin.post("/programs/new", data=dict(INPUT, name=name), follow_redirects=False)
    pid = int(r.headers["location"].split("/p/")[1].split("?")[0])
    for _ in range(40):
        drain()
        with session() as s:
            p = s.get(Program, pid)
            if (release and p.release_version) or (not release and get_record(s, pid, "skills_map")):
                break
        if release:
            admin.post(f"/p/{pid}/autopilot")
    drain()
    return pid


@pytest.fixture(scope="module")
def released(admin):
    return _make(admin, "Feature Test Program")


NEW_TABS = [
    "/design?tab=reuse",
    "/design?tab=coverage",
    "/quality?tab=catalog",
    "/quality?tab=catalog&ct=feed",
    "/learner?tab=progress",
    "/insights?tab=course",
    "/insights?tab=path",
    "/insights?tab=learners",
    "/improve?tab=cycle",
]


def test_new_tabs_and_workspace_pages_render(admin, released):
    for path in NEW_TABS:
        r = admin.get(f"/p/{released}{path}")
        assert r.status_code == 200, path
    for path in ("/portfolio", "/library", "/library?q=wireshark", "/governance"):
        assert admin.get(path).status_code == 200, path


def test_analytics_cover_every_week_and_learner(admin, released):
    with session() as s:
        a = analytics.get(s, released)
        bp = get_record(s, released, "blueprint").data
    assert len(a["weeks"]) == len(bp["courses"])
    for w in a["weeks"]:
        assert w["passed"] + w["failed"] + w["not_attempted"] == a["learners"]
    assert a["funnel"][0]["n"] == a["learners"] and len(a["roster"]) == a["learners"]
    lid = a["roster"][0]["learner"]
    r = admin.get(f"/p/{released}/insights?tab=learners&learner={lid}")
    assert r.status_code == 200 and "Knowledge graph" in r.text and 'role="img"' in r.text


def test_analytics_are_repeatable(released):
    with session() as s:
        m = get_record(s, released, "metrics", s.get(Program, released).release_version).data
        a1 = analytics.compute(s, released, m["release"], m)
        a2 = analytics.compute(s, released, m["release"], m)
    assert json.dumps(a1, sort_keys=True, default=str) == json.dumps(a2, sort_keys=True, default=str)


def test_catalog_feed_and_confirmation(admin, released):
    feed = json.loads(admin.get(f"/p/{released}/catalog/feed.json").content)
    assert feed["schema_org"]["@type"] == "Course" and feed["schema_org"]["teaches"]
    assert feed["schema_org"]["timeRequired"].startswith("PT")
    rows = list(csv.reader(io.StringIO(admin.get(f"/p/{released}/catalog/catalog.csv").text)))
    assert rows[1][0] == "Program" and any(r[0] == "Course" for r in rows[2:])
    admin.post(f"/p/{released}/catalog/confirm", data={"key": "short", "ct": "store"})
    with session() as s:
        assert get_record(s, released, "catalog").data["confirmed"]["short"]["by"]


def test_item_skill_confirmation_is_recorded(as_user, released):
    with session() as s:
        a = next(r.data for r in list_records(s, released, "asset") if r.data["asset_type"] == "assessment" and r.data["revisions"].get(str(r.data["revision"]), {}).get("items"))
        item = a["revisions"][str(a["revision"])]["items"][0]
    r = as_user("id1").post(f"/p/{released}/asset/{a['asset_id']}/item-skill", data={"item_id": item["item_id"], "skill_id": item["skill_id"]}, follow_redirects=False)
    assert "msg=" in r.headers["location"]
    with session() as s:
        d = get_record(s, released, "asset", a["asset_id"]).data
    assert d["item_skills"][item["item_id"]]["by"]


def test_reuse_matches_and_pull_into_a_new_program(admin, as_user, released):
    new = _make(admin, "Second Program Reusing Content", release=False)
    with session() as s:
        m = library.matches(s, new)
    hit = next(x for x in m if x["match"] and x["match"]["program_id"] == released)
    assert hit["score"] >= 60 and hit["recommendation"] in ("Reuse as is", "Adapt", "Adapt after fix", "Build new")
    r = as_user("id1").post(
        f"/p/{new}/reuse/pull",
        data={"target": "1.1", "source_program": released, "source_ref": hit["match"]["ref"], "kind": "Module", "mode": "copy", "skill_id": hit["skill_id"]},
        follow_redirects=False,
    )
    assert "msg=" in r.headers["location"], r.headers["location"]
    with session() as s:
        link = get_record(s, new, "reuse", "M-1.1").data
        plan = get_record(s, new, "reuse_plan").data
    assert link["source_program"] == released and link["checks"] and plan[hit["skill_id"]]["decision"] == "Copy and adapt"
    # the source Program's maintenance cycle now lists the linked Program
    assert admin.get(f"/p/{released}/improve?tab=cycle").status_code == 200


def test_credit_course_intake_starts_from_outcomes(admin):
    r = admin.post(
        "/programs/new",
        data={
            "program_type": "credit_course",
            "name": "Network Defense",
            "course_code": "CMIT 320",
            "credits": "3",
            "duration_weeks": "8",
            "weekly_hours": "10",
            "courses": "8",
            "course_outcomes": "Analyze network traffic with Wireshark\nUnderstand security policy",
            "program_outcomes": "Apply security controls to protect networks",
        },
        follow_redirects=False,
    )
    pid = int(r.headers["location"].split("/p/")[1].split("/")[0].split("?")[0])
    with session() as s:
        sp = get_record(s, pid, "spec")
        sp = sp.data if sp else None
        p = s.get(Program, pid)
    assert p.brief["program_type"] == "credit_course" and p.brief["sources"][0]["id"] == "SRC-OUTCOMES"
    page = admin.get(f"/p/{pid}/skills?tab=outcomes")
    assert page.status_code == 200 and "Course outcomes" in page.text and "cannot be observed" in page.text
    assert "Outcomes and skills" in page.text


def test_llm_output_is_stored_and_reused(monkeypatch):
    from engine import config
    from engine.clients import llm

    calls = []

    class FakeMessages:
        def create(self, **kw):
            calls.append(kw)
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=f"answer {len(calls)}")])

    class FakeClient:
        def __init__(self, **kw):
            self.messages = FakeMessages()

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=FakeClient))
    monkeypatch.setattr(config, "LLM_LIVE", True)
    a = llm.complete("tutor.answer", "system", "same question")
    b = llm.complete("tutor.answer", "system", "same question")
    assert a == b == "answer 1" and len(calls) == 1 and calls[0]["temperature"] == 0
    c = llm.complete("tutor.answer", "system", "same question", regenerate=True)
    assert c == "answer 2" and len(calls) == 2
    assert llm.complete("tutor.answer", "system", "same question") == "answer 2"


def test_learner_view_renders_course_lesson_and_progress(admin, released):
    home = admin.get(f"/p/{released}/learn")
    assert home.status_code == 200 and "Your course" in home.text and "Exit learner view" in home.text
    import re

    mod = re.search(rf'/p/{released}/learn/m/([^"?]+)', home.text)
    assert mod, "course home links to a lesson"
    lesson = admin.get(f"/p/{released}/learn/m/{mod.group(1)}")
    assert lesson.status_code == 200 and "Study assistant" in lesson.text
    assert admin.get(f"/p/{released}/learn/m/{mod.group(1)}?screen=99").status_code == 200
    assert admin.get(f"/p/{released}/learn/progress").status_code == 200
    assert "not released yet" in admin.get(f"/p/{released}/learn/m/NOPE").text


def test_library_export_and_jump_list(admin, released):
    r = admin.get("/library.csv?q=wireshark")
    assert r.status_code == 200 and r.text.startswith("Program,")
    j = admin.get("/jump").json()
    assert any(x["h"] == f"/p/{released}/learn" for x in j)


def test_governance_sections_reports_and_audit_views(admin, released):
    for v in ("facts", "prompts", "models", "evaluation", "incidents", "changes"):
        assert admin.get(f"/governance?view={v}").status_code == 200
    r = admin.get(f"/p/{released}/insights?tab=reports&report=nope")
    assert r.status_code == 200
    for who in ("", "people", "workers", "decisions"):
        assert admin.get(f"/p/{released}/audit?tab=activity&who={who}").status_code == 200
    csv_ = admin.get(f"/p/{released}/audit.csv")
    assert csv_.status_code == 200 and csv_.text.startswith("When (UTC)")


def test_demo_programs_never_call_live_services(admin, monkeypatch):
    from engine import config, demo
    from engine.clients import lightcast, llm
    from engine.programs import create_program, sample_brief

    pid = create_program(dict(sample_brief(), name="Demo guard check", demo=True))
    monkeypatch.setattr(config, "LLM_LIVE", True)
    monkeypatch.setattr(config, "LIGHTCAST_LIVE", True)
    assert demo.is_demo(pid)
    assert llm.complete("design.blueprint", "s", "u", program_id=pid) is None
    assert not llm.available(pid)
    assert isinstance(lightcast.client(pid), lightcast.MockLightcast)
    tok = demo.set_current(pid)
    try:
        assert llm.complete("design.blueprint", "s", "u") is None
    finally:
        demo.reset(tok)
