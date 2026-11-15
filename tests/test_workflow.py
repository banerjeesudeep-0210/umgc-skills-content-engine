"""End to end: a Program runs through every stage with the demo autopilot, then every page and download works."""

from __future__ import annotations

import io

import pytest
from conftest import drain
from openpyxl import load_workbook

from engine.db import Gate, Program, get_record, list_records, session

SECTIONS = [
    "",
    "/setup?tab=spec",
    "/setup?tab=team",
    "/setup?tab=schedule",
    "/skills?tab=sources",
    "/skills?tab=map",
    "/skills?tab=competencies",
    "/skills?tab=validation",
    "/design?tab=courses",
    "/design?tab=modules",
    "/design?tab=objectives",
    "/design?tab=assessments",
    "/design?tab=coverage",
    "/design?tab=gate",
    "/develop?tab=outline",
    "/develop?tab=weekly",
    "/develop?tab=board",
    "/develop?tab=reviews",
    "/develop?tab=comments",
    "/develop?tab=guides",
    "/quality?tab=qa",
    "/quality?tab=a11y",
    "/quality?tab=sampling",
    "/quality?tab=deliverables",
    "/quality?tab=releases",
    "/learner?tab=preview",
    "/learner?tab=tutor",
    "/learner?tab=integration",
    "/insights?tab=dashboard",
    "/insights?tab=reports",
    "/insights?tab=demographics",
    "/improve?tab=tickets",
    "/improve?tab=refresh",
    "/improve?tab=recurring",
    "/improve?tab=releases",
    "/trace?tab=explorer",
    "/trace?tab=workbook",
    "/trace?tab=attd",
    "/trace?tab=exports",
    "/audit?tab=activity",
    "/audit?tab=history",
    "/audit?tab=api",
]


@pytest.fixture(scope="module")
def live_program(admin):
    r = admin.post(
        "/programs/new",
        data={
            "name": "Network Support Foundations",
            "occupation": "Network Support Specialist",
            "credential": "CompTIA Network+",
            "duration_weeks": "3",
            "weekly_hours": "12",
            "courses": "3",
            "region_state": "va",
            "src1_title": "Exam objectives",
            "src1": "Configure TCP/IP, DHCP and DNS. Troubleshoot connectivity with Wireshark. Explain subnetting and VLANs. Configure firewalls and access control lists.",
        },
        follow_redirects=False,
    )
    pid = int(r.headers["location"].split("/p/")[1].split("?")[0])
    for _ in range(40):
        drain()
        with session() as s:
            p = s.get(Program, pid)
            if p.release_version:
                break
        admin.post(f"/p/{pid}/autopilot")
    drain()
    return pid


def test_program_reaches_a_live_release(live_program):
    with session() as s:
        p = s.get(Program, live_program)
        assert p.release_version, f"stuck at {p.stage} / {p.status}"
        bp = get_record(s, live_program, "blueprint").data
        assert len(bp["courses"]) == 3  # duration drives the Blueprint
        assert get_record(s, live_program, "outline") is not None
        assert s.query(Gate).filter(Gate.program_id == live_program, Gate.gate_key == "magic.outline", Gate.status == "approved").count() == 1
        assert all(a.data["state"] == "validated" for a in list_records(s, live_program, "asset"))
        sm = get_record(s, live_program, "skills_map").data
        assert sm["region_state"] == "VA"


def test_every_section_renders_for_admin(admin, live_program):
    for path in SECTIONS:
        r = admin.get(f"/p/{live_program}{path}")
        assert r.status_code == 200, path
        assert ("U" + "MGC") not in r.text, path


def test_every_section_renders_for_a_client_member(admin, as_user, live_program):
    as_user("pm1").post(f"/p/{live_program}/setup/team", data={"m0_name": "Lead", "m0_role": "Client Program Lead", "m0_username": "lead1"})
    lead = as_user("lead1")
    for path in SECTIONS:
        assert lead.get(f"/p/{live_program}{path}").status_code == 200, path


def test_workbook_has_no_blank_cells(admin, live_program):
    r = admin.get(f"/p/{live_program}/download/workbook")
    wb = load_workbook(io.BytesIO(r.content))
    assert {"Outline", "Weekly_Map", "Skills", "Trace_Matrix", "Data_Dictionary"} <= set(wb.sheetnames)
    for ws in wb.worksheets:
        if ws.title == "README":
            continue
        assert ws.max_row >= 2, f"{ws.title} is empty"
        for row in ws.iter_rows(values_only=True):
            assert all(v not in (None, "") for v in row), f"blank cell in {ws.title}"


def test_documents_reports_and_packages_download(admin, live_program):
    for key in ("pmp", "schedule", "guides", "testplan", "readiness", "monthly", "attd"):
        r = admin.get(f"/p/{live_program}/doc/{key}.docx")
        assert r.status_code == 200 and r.content[:2] == b"PK", key
    for key in ("progress", "engagement", "items", "xapi"):
        assert admin.get(f"/p/{live_program}/reports/{key}.csv").status_code == 200
    with session() as s:
        ver = s.get(Program, live_program).release_version
    r = admin.get(f"/p/{live_program}/download/package/{ver}")
    assert r.status_code == 200 and r.content[:2] == b"PK"


def test_grid_save_recomputes_and_locks_after_approval(as_user, live_program):
    r = as_user("lxa1").post(f"/p/{live_program}/grid/skills", json={"rows": []})
    assert r.status_code == 409  # skills map approved at Gate 1, so it is locked until reopened
    r = as_user("lxa1").post(f"/p/{live_program}/skills/reopen", data={"what": "skills", "note": "Add a skill"}, follow_redirects=False)
    assert "msg=" in r.headers["location"]
    with session() as s:
        rows = [
            {
                "_id": k["skill_id"],
                "skill_id": k["skill_id"],
                "name": k.get("lightcast_skill_name") or k["name"],
                "statement": k["statement"],
                "competency_id": k["competency_id"],
                "tier": k["tier"],
                "exit_level": k["exit_level"],
                "sme_criticality": 4,
                "entry_level_fit": 4,
            }
            for k in get_record(s, live_program, "skills_map").data["skills"]
        ]
    rows.append({"_id": "new1", "name": "Wireshark", "statement": "Capture and filter packets", "competency_id": rows[0]["competency_id"]})
    r = as_user("sme1").post(f"/p/{live_program}/grid/skills", json={"rows": rows})
    assert r.status_code == 200
    d = r.json()
    assert d["skills"] == len(rows) and any(p["_id"] == "new1" and p["skill_id"] for p in d["patches"])
