"""Create Programs and drive demo runs."""

from __future__ import annotations

import json

from sqlalchemy import select

from . import config, methodology
from . import spec as specmod
from .db import Gate, Program, log, session
from .orchestrator import advance, decide_gate


def sample_brief() -> dict:
    return json.loads((config.SEED / "sample_program.json").read_text("utf-8"))


def create_program(brief: dict) -> int:
    with session() as s:
        p = Program(name=brief["name"], brief=brief, stage="define", status="running")
        s.add(p)
        s.flush()
        pid = p.id
        methodology.assign(s, p, methodology.key_for_brief(brief), "Statement of Work")
        log(
            s,
            pid,
            "Statement of Work",
            "define",
            f"Program created: {brief['name']}. Lightcast {'live' if config.LIGHTCAST_LIVE else 'mock'}, Claude {'live' if config.LLM_LIVE else 'mock'}.",
        )
    advance(pid)
    return pid


def new_brief(
    name,
    occupation_title,
    lot_name,
    specialized,
    credential,
    sources: list[dict],
    duration_weeks=5,
    weekly_hours=10.0,
    courses=None,
    subject_area="",
    audience="",
    start_date="",
    task_order="",
    required_modules="",
    assessment_requirements="",
    region_state="",
) -> dict:
    """A Statement of Work brief. Duration (weeks), weekly learner hours and the number of Courses drive the Blueprint:
    by default one Course per week, sized to the weekly hours."""
    weeks = max(1, min(52, int(duration_weeks or 5)))
    return {
        "name": name,
        "sample": False,
        "region_state": (region_state or "").strip().upper()[:2],
        "task_order": task_order or "",
        "subject_area": subject_area,
        "audience": audience,
        "duration_weeks": weeks,
        "weekly_hours": float(weekly_hours or 10),
        "courses": int(courses or weeks),
        "start_date": start_date or None,
        "required_modules": required_modules,
        "assessment_requirements": assessment_requirements,
        "occupation": {
            "title": occupation_title,
            "lot_occupation_name": lot_name or occupation_title,
            "lot_specialized_occupation_name": specialized or "",
            "geography": f"{(region_state or '').strip().upper() or 'National'}, with national comparison",
            "experience_band": "0-2 years",
        },
        "credential": credential,
        "sources": sources,
        "reference": {},
    }


def autopilot_step(program_id: int, who: str = "Demo reviewer") -> int:
    """Approve every pending gate that exit criteria allow, and return blocked validation gates for revision.
    For demos and tests only; real runs use named reviewers in the dashboard."""
    n = 0
    with session() as s:
        gates = [(g.gate_key, g.kind, g.evidence) for g in s.execute(select(Gate).where(Gate.program_id == program_id, Gate.status == "pending")).scalars()]
    for key, kind, ev in gates:
        if kind == "validation":
            blocking = [f for f in ev.get("findings", []) if f["severity"] in ("critical", "high")]
            if blocking:
                err = decide_gate(program_id, key, "return", who, "Fix: " + "; ".join(f["message"] for f in blocking))
            else:
                err = decide_gate(program_id, key, "approve", who, "Findings reviewed; documented decision", force=True)
        else:
            if key == "magic.employers":
                from .db import get_record

                with session() as s:
                    r = get_record(s, program_id, "skills_map")
                    d = dict(r.data)
                    d["employers"] = d.get("employers") or ["[Demo employer 1]", "[Demo employer 2]", "[Demo employer 3, client nominee]"]
                    r.data = d
            err = decide_gate(program_id, key, "approve", who, "Approved (sandbox fast-forward)")
        n += not err
    return n


INTAKE_ASK = {
    "name": "Name the Program or course.",
    "occupation": "Name the target occupation.",
    "course_outcomes": "Enter the course outcomes from the faculty or the catalog, one per line.",
    "credits": "Enter the credit hours.",
}


def brief_from_fields(f: dict) -> tuple:
    """A brief from New Program form fields (or a seed file with the same fields). Returns (brief, profile, error)."""
    f = dict(f)
    ptype = f.get("program_type", "workforce")
    if ptype not in dict(specmod.PROGRAM_TYPES):
        ptype = "workforce"
    prof = methodology.SEED_BY_KEY[methodology.key_for(ptype, f.get("competency_based") == "on")]
    missing = [k for k in prof["intake_schema"]["required"] if k in INTAKE_ASK and not str(f.get(k, "")).strip()]
    if missing:
        return None, prof, INTAKE_ASK[missing[0]]
    if not f.get("occupation", "").strip():
        f["occupation"] = f.get("subject_area", "").strip() or f["name"].strip()
    srcs = []
    for i in (1, 2, 3):
        txt = f.get(f"src{i}", "").strip()
        if txt:
            srcs.append({"id": ["SRC-EXAM", "SRC-OUTCOMES", "SRC-JOBS"][i - 1], "type": f.get(f"src{i}_title", ""), "title": f.get(f"src{i}_title", ""), "text": txt})
    try:
        weeks = int(f.get("duration_weeks") or 5)
        hours = float(f.get("weekly_hours") or 10)
        courses = int(f.get("courses") or weeks)
    except ValueError:
        return None, None, "Duration, weekly hours and Courses must be numbers."
    b = new_brief(
        f["name"].strip(),
        f["occupation"].strip(),
        f.get("lot", ""),
        f.get("specialized", ""),
        f.get("credential", ""),
        srcs,
        weeks,
        hours,
        courses,
        f.get("subject_area", ""),
        f.get("audience", ""),
        f.get("start_date", ""),
        f.get("task_order", ""),
        f.get("required_modules", ""),
        f.get("assessment_requirements", ""),
        f.get("region_state", ""),
    )
    b["program_type"] = ptype
    if prof["entry_anchor"] == "outcomes":
        outs = [x.strip() for x in f.get("course_outcomes", "").splitlines() if x.strip()]
        b["credit"] = {
            "catalog_description": f.get("catalog_description", "").strip(),
            "credits": f.get("credits", "3"),
            "level": f.get("level", "Undergraduate"),
            "competency_based": f.get("competency_based") == "on",
            "prerequisites": f.get("prerequisites", "").strip(),
            "instructor_led": True,
            "program_outcomes": [x.strip() for x in f.get("program_outcomes", "").splitlines() if x.strip()],
            "course_outcomes": outs,
            "course_code": f.get("course_code", "").strip(),
        }
        # the faculty-owned outcomes are the primary source: Lightcast tags the skills they contain
        b["sources"] = [{"id": "SRC-OUTCOMES", "type": "Course outcomes (faculty)", "title": "Course outcomes (faculty)", "text": "\n".join(outs)}] + [
            x for x in b.get("sources", []) if x["id"] != "SRC-OUTCOMES"
        ]
    return b, prof, ""
