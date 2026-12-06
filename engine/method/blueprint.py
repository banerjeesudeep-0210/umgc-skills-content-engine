"""Outcomes-first Blueprint (Backward Design) for credit profiles: start from the faculty's course outcomes, decide
the evidence (assessments at each outcome's Bloom level), then plan the learning activities.

Weeks run in rising Bloom order. Each outcome gets at least one week: scaffold objectives one level below the
outcome, a target-level objective, a knowledge check on the scaffold and an applied assessment at the target level.
Extra weeks go to the highest-level outcomes. The last week integrates everything in a capstone at the highest
outcome level. Skills the outcomes do not name are taught in the week of the outcome that shares their competency.
"""

from __future__ import annotations

from ..outcomes import check
from .shared import BLOOM_ORDER, rank


def _below(level: str) -> str:
    r = rank(level)
    return BLOOM_ORDER[max(1, r - 2)] if r > 1 else "Remember"


def build(sm: dict, credit: dict, n_courses: int, total_hours: float, items_per_skill: int = 2) -> dict | None:
    oc = [o for o in check(credit.get("course_outcomes", []), credit.get("program_outcomes", []), sm) if o["bloom"] in BLOOM_ORDER]
    if not oc:
        return None
    skills = {k["skill_id"]: k for k in sm["skills"]}
    n = max(2, int(n_courses))
    order = sorted(oc, key=lambda o: (rank(o["bloom"]), o["n"]))
    weeks_for = {o["n"]: 1 for o in order}
    spare = max(0, (n - 1) - len(order))
    for o in sorted(order, key=lambda o: (-rank(o["bloom"]), -len(o["skills"]), o["n"])):
        if spare <= 0:
            break
        weeks_for[o["n"]] += 1
        spare -= 1
    plan = [o for o in order for _ in range(weeks_for[o["n"]])][: n - 1]
    tagged = {sid for o in oc for sid, _, _ in o["skills"]}
    leftovers = [k for sid, k in skills.items() if sid not in tagged]
    hours = round((total_hours or n * 10) / n, 1)
    objectives, courses, assessments, prereqs = [], [], [], []
    seen_outcome = {}

    def obj(oid, stmt, lvl, sids, comp=None):
        objectives.append(
            {
                "objective_id": oid,
                "level": "module objective",
                "statement": stmt,
                "bloom_level": lvl,
                "competency_id": comp,
                "skill_ids": sids,
                "module_ids": [oid],
                "outcome": None,
            }
        )
        return objectives[-1]

    for ci, o in enumerate(plan, 1):
        cid = f"CRS{ci}"
        first = o["n"] not in seen_outcome
        seen_outcome.setdefault(o["n"], ci)
        sids = [sid for sid, _, _ in o["skills"]]
        comps = {skills[s].get("competency_id") for s in sids if s in skills}
        extra = [k["skill_id"] for k in leftovers if first and k.get("competency_id") in comps and k["skill_id"] not in tagged]
        tagged.update(extra)
        mods, kc_objs = [], []
        for j, sid in enumerate(sids + extra, 1):
            k = skills.get(sid)
            if not k:
                continue
            oid = f"{ci}.{j}"
            lvl = _below(o["bloom"]) if sid in sids else "Apply"
            verb = {"Remember": "Identify", "Understand": "Explain", "Apply": "Use", "Analyze": "Examine"}.get(lvl, "Explain")
            st = (
                f"{verb} {k.get('lightcast_skill_name') or k['name']} as it applies to: {o['text'].rstrip('.')}"
                if first or sid not in sids
                else f"Practice {k.get('lightcast_skill_name') or k['name']} in a new scenario: {o['text'].rstrip('.')}"
            )
            ob = obj(oid, st, lvl if first else o["bloom"], [sid], k.get("competency_id"))
            ob["outcome"] = o["n"]
            kc_objs.append(oid)
            mods.append({"module_id": oid, "title": k.get("lightcast_skill_name") or k["name"], "type": "lesson", "objective_ids": [oid], "skill_ids": [sid], "assessment_ids": []})
        tid = f"{ci}.{len(mods) + 1}"
        tob = obj(tid, o["text"].rstrip(".") + ".", o["bloom"], sids, skills[sids[0]].get("competency_id") if sids and sids[0] in skills else None)
        tob["outcome"] = o["n"]
        mods.append(
            {"module_id": tid, "title": f"Applied assignment: CO{o['n']}", "type": "lab", "objective_ids": [tid], "skill_ids": sids + extra, "assessment_ids": [f"LAB{ci}"]}
        )
        measured = sids + extra
        assessments += [
            {
                "assessment_id": f"KC{ci}",
                "name": f"Knowledge Check {ci}",
                "type": "knowledge check",
                "course_id": cid,
                "auto_grade": "score",
                "items_count": max(5, len(measured) * items_per_skill),
                "rubric_rows": 0,
                "objective_ids": kc_objs,
                "measured": measured,
                "practiced": [],
                "performance_task": False,
            },
            {
                "assessment_id": f"LAB{ci}",
                "name": f"Assignment {ci}: CO{o['n']}",
                "type": "lab",
                "course_id": cid,
                "auto_grade": "pass/fail",
                "items_count": 1,
                "rubric_rows": max(1, len(measured)),
                "objective_ids": [tid],
                "measured": measured,
                "practiced": [],
                "performance_task": True,
            },
        ]
        short = o["text"].split(" and ")[0][:70]
        courses.append(
            {
                "course_id": cid,
                "name": f"Week {ci}: {short}"[:120],
                "learner_hours": hours,
                "online_hours": round(hours * 0.35, 1),
                "reading_hours": round(hours * 0.2, 1),
                "practice_hours": round(hours * 0.45, 1),
                "assessment_ids": [f"KC{ci}", f"LAB{ci}"],
                "modules": mods,
                "outcomes": [o["n"]],
            }
        )
        if ci > 1:
            prereqs.append({"from_id": f"CRS{ci - 1}", "to_id": cid, "relation_type": "course_sequence", "rationale": "Rising Bloom level (Backward Design)"})
    # integration week and capstone at the highest outcome level
    ci = len(courses) + 1
    cid = f"CRS{ci}"
    top = max(oc, key=lambda o: rank(o["bloom"]))
    left = [k["skill_id"] for k in leftovers if k["skill_id"] not in tagged]
    core = sorted({sid for o in oc for sid, _, _ in o["skills"]} | {k["skill_id"] for k in skills.values() if k.get("tier") == "Core"})
    mods = []
    for j, sid in enumerate(left, 1):
        k = skills[sid]
        oid = f"{ci}.{j}"
        obj(oid, f"Use {k.get('lightcast_skill_name') or k['name']} within the integrated project", "Apply", [sid], k.get("competency_id"))
        mods.append({"module_id": oid, "title": k.get("lightcast_skill_name") or k["name"], "type": "lesson", "objective_ids": [oid], "skill_ids": [sid], "assessment_ids": []})
    cap_oid = f"{ci}.{len(mods) + 1}"
    cob = obj(cap_oid, f"Integrate the course outcomes in one project: {top['text'].rstrip('.')}, and defend the choices made.", top["bloom"], core)
    cob["outcome"] = top["n"]
    mods.append({"module_id": cap_oid, "title": "Capstone project and defense", "type": "lab", "objective_ids": [cap_oid], "skill_ids": core, "assessment_ids": ["CAPT"]})
    assessments.append(
        {
            "assessment_id": "CAPT",
            "name": "Course Capstone",
            "type": "capstone",
            "course_id": cid,
            "auto_grade": "pass/fail",
            "items_count": 1,
            "rubric_rows": len(core),
            "objective_ids": [cap_oid] + [m["module_id"] for m in mods[:-1]],
            "measured": core + left,
            "practiced": [],
            "performance_task": True,
        }
    )
    if left:
        assessments.append(
            {
                "assessment_id": f"KC{ci}",
                "name": f"Knowledge Check {ci}",
                "type": "knowledge check",
                "course_id": cid,
                "auto_grade": "score",
                "items_count": max(5, len(left) * items_per_skill),
                "rubric_rows": 0,
                "objective_ids": [m["module_id"] for m in mods[:-1]],
                "measured": left,
                "practiced": [],
                "performance_task": False,
            }
        )
    courses.append(
        {
            "course_id": cid,
            "name": f"Week {ci}: Integration and capstone",
            "learner_hours": hours,
            "online_hours": round(hours * 0.3, 1),
            "reading_hours": round(hours * 0.15, 1),
            "practice_hours": round(hours * 0.55, 1),
            "assessment_ids": ["CAPT"] + ([f"KC{ci}"] if left else []),
            "modules": mods,
            "outcomes": [o["n"] for o in oc],
        }
    )
    prereqs.append({"from_id": f"CRS{ci - 1}", "to_id": cid, "relation_type": "course_sequence", "rationale": "Capstone integrates every outcome"})
    return {"objectives": objectives, "courses": courses, "assessments": assessments, "prerequisites": prereqs, "credentials": []}
