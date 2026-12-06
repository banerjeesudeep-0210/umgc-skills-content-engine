"""Profile A depth: task list with employer validation, competency map, whole-task sequence (4C/ID), clock-hour map
and credential alignment. Drafts come from the Lightcast skills map and the Blueprint; people validate and edit."""

from __future__ import annotations

import re

from . import check, saved, view
from .shared import Program, assess_hours, memo, rank

CRIT = {"Core": "High", "Supporting": "Medium"}


# ---------------------------------------------------------------- task list (job task analysis)
def draft_tasks(P: Program) -> dict:
    duties = []
    skills = P.skills
    for n, c in enumerate((P.sm or {}).get("competencies", []), start=1):
        tasks = []
        for m, sid in enumerate(c.get("skill_ids", []), start=1):
            k = skills.get(sid)
            if not k:
                continue
            stmt = re.sub(r"\s+", " ", k.get("statement") or f"Apply {k['name']} on the job").strip().rstrip(".")
            tasks.append(
                {
                    "task_id": f"T{n}.{m}",
                    "statement": stmt,
                    "skill_ids": [sid],
                    "lightcast_skill_ids": [k.get("lightcast_skill_id")] if k.get("lightcast_skill_id") else [],
                    "criticality": CRIT.get(k.get("tier"), "Low"),
                    "frequency": "Weekly" if k.get("tier") == "Core" else "Monthly",
                    "validations": [],
                }
            )
        name = re.sub(r"^Competency \d+:\s*", "", c.get("name", "")) or f"Duty {n}"
        duties.append({"duty_id": f"D{n}", "name": name, "competency_id": c["competency_id"], "tasks": tasks})
    return {"duties": duties, "origin": "Drafted from the Lightcast skills map (skills, postings and the credential); validated by employers."}


@memo
def tasks(P: Program) -> dict:
    sv = saved(P.s, P.pid, "task_list")
    d = sv or draft_tasks(P)
    d["is_draft"] = sv is None
    allt = [t for du in d["duties"] for t in du["tasks"]]
    emps = {}
    for t in allt:
        for v in t.get("validations", []):
            if v.get("decision") == "validated":
                emps.setdefault(v["employer"], set()).add(t["task_id"])
    d["all"] = allt
    d["validated"] = [t for t in allt if any(v.get("decision") == "validated" for v in t.get("validations", []))]
    d["employers"] = {e: len(ts) for e, ts in sorted(emps.items())}
    d["employers_full"] = sorted(e for e, ts in emps.items() if len(ts) == len(allt) and allt)
    linked = {sid for t in allt for sid in t.get("skill_ids", [])}
    d["unlinked_skills"] = [k for sid, k in P.skills.items() if sid not in linked]
    return d


@view("skills", "tasks")
def v_tasks(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/tasks.html", "tl": tasks(P) if P.sm else None, "skills": P.skills, "suggested_employers": (P.sm or {}).get("employers", [])}


@check("task_validated")
def c_task_validated(P):
    t = tasks(P)
    n, v = len(t["all"]), len(t["validated"])
    return bool(n) and v == n, f"{v} of {n} tasks validated by an employer; {len(t['employers_full'])} employers validated every task", "skills?tab=tasks"


@check("skill_task_link")
def c_skill_task(P):
    t = tasks(P)
    u = t["unlinked_skills"]
    return not u and bool(P.skills), ("Every skill links to a task" if not u else "Skills with no task: " + ", ".join(k["skill_id"] for k in u)), "skills?tab=tasks"


# ---------------------------------------------------------------- competency map
@memo
def competency_map(P: Program) -> list:
    t = tasks(P)
    comps = {c["competency_id"]: c for c in (P.sm or {}).get("competencies", [])}
    rows = []
    for du in t["duties"]:
        for tk in du["tasks"]:
            for sid in tk.get("skill_ids", []):
                k = P.skills.get(sid, {})
                c = comps.get(k.get("competency_id") or du.get("competency_id"), {})
                rows.append(
                    {
                        "task": tk,
                        "duty": du["name"],
                        "competency": c.get("name", ""),
                        "skill": k,
                        "criterion": f"Performs {k.get('lightcast_skill_name') or k.get('name', '')} to the rubric at the {k.get('exit_level', 'Proficient')} level"
                        + (f"; {c.get('performance_criteria')}" if c.get("performance_criteria") else ""),
                        "assessed_in": [a["assessment_id"] for a in P.assessments if sid in a.get("measured", [])],
                    }
                )
    return rows


@view("design", "competency_map")
def v_cmap(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/competency_map.html", "rows": competency_map(P) if P.sm else []}


# ---------------------------------------------------------------- whole-task sequence (4C/ID)
@memo
def sequence(P: Program) -> dict:
    sv = (saved(P.s, P.pid, "sequence") or {}).get("modules", {})
    t = tasks(P)
    by_skill = {sid: tk for tk in t["all"] for sid in tk.get("skill_ids", [])}
    objs = P.objectives
    kc = {sid: a for a in P.assessments if a.get("type") == "knowledge check" for sid in a.get("measured", [])}
    rows = []
    for i, m in enumerate(P.modules):
        sk = [P.skills[x] for x in m.get("skill_ids", []) if x in P.skills]
        names = [k.get("lightcast_skill_name") or k["name"] for k in sk]
        task = next((by_skill[x] for x in m.get("skill_ids", []) if x in by_skill), None)
        lvl = max([rank(objs[o]["bloom_level"]) for o in m.get("objective_ids", []) if o in objs] or [0])
        complexity = round(len(sk) + lvl + i * 0.01, 2)
        d = {
            "learning_task": (task["statement"] if task else f"Complete a realistic task using {', '.join(names)}") + ".",
            "supporting": "Concepts and mental models for " + (", ".join(names) or "this Module") + ", with a worked example.",
            "procedure": "Just-in-time job aid: step-by-step procedure for " + (names[0] if names else "the task") + ", shown at the point of use.",
            "part_task": ("Part-task practice: " + ", ".join(sorted({kc[x]["name"] for x in m.get("skill_ids", []) if x in kc})))
            if any(x in kc for x in m.get("skill_ids", []))
            else "Part-task practice: drill items for recurring steps.",
        }
        d.update({k: v for k, v in sv.get(m["module_id"], {}).items() if k in d})
        rows.append({"m": m, "names": names, "complexity": complexity, "level": lvl, "edited": m["module_id"] in sv, **d})
    # 4C/ID orders task classes simple to complex; here a task class is a Course (week). Modules inside a class
    # may vary. A class is flagged when it runs clearly simpler than an earlier one.
    classes = []
    for c in P.courses:
        cs = [r["complexity"] for r in rows if r["m"]["course_id"] == c["course_id"] and r["names"]]
        classes.append({"course_id": c["course_id"], "name": c["name"], "mean": round(sum(cs) / len(cs), 1) if cs else None})
    out_of_order, top = [], 0.0
    for k in classes:
        if k["mean"] is None:
            continue
        k["dip"] = k["mean"] < top - 0.75
        if k["dip"]:
            out_of_order.append(k["course_id"])
        top = max(top, k["mean"])
    return {"rows": rows, "classes": classes, "out_of_order": out_of_order, "ok": bool(rows) and not out_of_order}


@view("design", "sequence")
def v_sequence(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/sequence.html", "seq": sequence(P) if P.bp else None}


@check("whole_task_order")
def c_order(P):
    q = sequence(P)
    if not q["rows"]:
        return False, "No Blueprint yet", "design?tab=sequence"
    return (
        q["ok"],
        (
            "Task classes (Courses) run simple to complex"
            if q["ok"]
            else "Simpler than an earlier Course: " + ", ".join(q["out_of_order"]) + ". Consider reordering or raising task complexity."
        ),
        "design?tab=sequence",
    )


# ---------------------------------------------------------------- clock-hour map
@memo
def clock_hours(P: Program) -> dict:
    sv = (saved(P.s, P.pid, "clock_hours") or {}).get("rows", {})
    seat = {r["course_id"]: r for r in (P.bp or {}).get("seat_time", {}).get("rows", [])}
    rows = []
    for c in P.courses:
        st = seat.get(c["course_id"], {})
        prac = float(st.get("practice", c.get("practice_hours", 0)))
        # assessment time is carved out of practice time, so the map always sums to the Blueprint's seat time
        ah = round(min(prac, sum(assess_hours(a) for a in P.assessments if a.get("course_id") == c["course_id"])), 1)
        d = {
            "instruction": round(float(st.get("online", c.get("online_hours", 0))) + float(st.get("reading", c.get("reading_hours", 0))), 1),
            "assessment": ah,
            "practice": round(prac - ah, 1),
        }
        d.update({k: float(v) for k, v in sv.get(c["course_id"], {}).items() if k in d})
        d["total"] = round(d["instruction"] + d["practice"] + d["assessment"], 1)
        rows.append({"course_id": c["course_id"], "name": c["name"], "edited": c["course_id"] in sv, **d})
    total = round(sum(r["total"] for r in rows), 1)
    lo, hi = P.profile.get("clock_hour_min", 150), P.profile.get("clock_hour_max", 599)
    return {
        "rows": rows,
        "total": total,
        "lo": lo,
        "hi": hi,
        "ok": lo <= total <= hi,
        "sums": {k: round(sum(r[k] for r in rows), 1) for k in ("instruction", "practice", "assessment")},
    }


@view("design", "timemap")
def v_timemap(s, pid, profile, request):
    """One tab key, three time maps: the profile's design template names which one."""
    kind = profile["design_templates"]["time_map"]
    P = Program(s, pid, profile)
    if not P.bp:
        return {"tpl": "method/empty.html", "what": "the Blueprint"}
    if kind == "clock_hours":
        return {"tpl": "method/timemap_clock_hours.html", "ch": clock_hours(P)}
    if kind == "workload":
        from .credit import workload

        return {"tpl": "method/timemap_workload.html", "wl": workload(P)}
    from .cbe import pacing

    return {"tpl": "method/timemap_pacing_guide.html", "pg": pacing(P)}


@check("clock_hours")
def c_clock(P):
    ch = clock_hours(P)
    return ch["ok"], f"{ch['total']} clock hours (range {ch['lo']} to {ch['hi']})", "design?tab=timemap"


# ---------------------------------------------------------------- credential alignment
@memo
def exam_objectives(P: Program) -> list:
    from ..db import list_records

    texts = [r.data.get("text", "") for r in list_records(P.s, P.pid, "source") if "EXAM" in (r.data.get("source_id") or r.key or "").upper()]
    if not texts:
        from ..db import Program as Prog

        b = P.s.get(Prog, P.pid).brief or {}
        texts = [x.get("text", "") for x in b.get("sources", []) if "EXAM" in x.get("id", "").upper()]
    objs = []
    for line in "\n".join(texts).splitlines():
        line = line.strip()
        m = re.match(r"^([A-Z][\w+/\- .]{1,60}):\s+(.{10,})$", line)
        if m and not m.group(1).lower().startswith("domain"):
            objs.append({"name": m.group(1).strip(), "text": m.group(2).strip()})
    if not objs:
        objs = [{"name": "", "text": x.strip()} for x in re.split(r"(?<=[.])\s+", "\n".join(texts)) if len(x.strip()) > 15]
    return objs


@memo
def credential_alignment(P: Program) -> dict:
    rows = []
    for i, o in enumerate(exam_objectives(P), start=1):
        txt = (o["name"] + " " + o["text"]).lower()
        sk = [k for k in P.skills.values() if (k.get("lightcast_skill_name") or k["name"]).lower() in txt or k["name"].lower() == o["name"].lower()]
        ids = {k["skill_id"] for k in sk}
        items = P.items_for(ids)
        demos = [a for a in P.assessments if ids & set(a.get("measured", [])) and a.get("type") in ("lab", "capstone", "project")]
        kcs = [a for a in P.assessments if ids & set(a.get("measured", [])) and a.get("type") == "knowledge check"]
        rows.append({"n": i, "o": o, "skills": sk, "n_items": len(items), "kcs": kcs, "demos": demos, "mapped": bool(items or kcs or demos)})
    n = len(rows)
    m = sum(1 for r in rows if r["mapped"])
    return {"rows": rows, "n": n, "mapped": m, "ok": bool(n) and m == n, "credential": P.pr.get("credential", "")}


@view("develop", "credential")
def v_credential(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/credential.html", "ca": credential_alignment(P) if P.bp else None}


@check("credential_alignment")
def c_credential(P):
    ca = credential_alignment(P)
    return ca["ok"], f"{ca['mapped']} of {ca['n']} exam objectives mapped to items or demonstrations", "develop?tab=credential"


@check("coverage_rules")
def c_coverage(P):
    cov = (P.bp or {}).get("coverage", {})
    return bool(cov.get("all_passed")), ("All coverage rules pass" if cov.get("all_passed") else "One or more coverage rules fail"), "design?tab=coverage"
