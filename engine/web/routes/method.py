"""Form posts for the methodology screens (task list, sequence, time maps, interaction plan, alignment, mastery,
quality review, readiness rubric, release sign-off and the Crosswalk). Views are rendered by the section pages
through engine.method.context; this module only changes records."""

from __future__ import annotations

import csv
import io
import json

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ... import methodology
from ...db import get_record, locked, log, session
from ...method import crosswalk as cw
from ...method import save, saved, stamp
from ...method.shared import TOUCH, Program
from ..core import back, deny, role, who

router = APIRouter()


async def _form(request) -> dict:
    return dict((await request.form()).items())


def _num(v, default=0.0, lo=0.0, hi=999.0) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- task list
@router.post("/p/{pid}/method/tasks")
async def tasks_save(request: Request, pid: int):
    url = f"/p/{pid}/skills?tab=tasks"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    from ...method.noncredit import tasks

    with locked(pid) as s:
        P = Program(s, pid, methodology.for_program(s, pid))
        tl = tasks(P)
        duties = json.loads(json.dumps(tl["duties"]))
        for du in duties:
            keep = []
            for t in du["tasks"]:
                if f.get(f"rm_{t['task_id']}") == "on":
                    continue
                txt = f.get(f"t_{t['task_id']}", t["statement"]).strip()
                if txt and txt != t["statement"]:
                    t["statement"], t["validations"] = txt, []  # changed wording needs validating again
                keep.append(t)
            du["tasks"] = keep
        new, did, sid = f.get("new_statement", "").strip(), f.get("new_duty", ""), f.get("new_skill", "")
        if new:
            du = next((d for d in duties if d["duty_id"] == did), duties[0] if duties else None)
            if du is None:
                return back(url, err="Add a skills map before adding tasks.")
            n = max([int(t["task_id"].split(".")[1]) for t in du["tasks"]] or [0]) + 1
            k = P.skills.get(sid, {})
            du["tasks"].append(
                {
                    "task_id": f"T{du['duty_id'][1:]}.{n}",
                    "statement": new,
                    "skill_ids": [sid] if sid else [],
                    "lightcast_skill_ids": [k["lightcast_skill_id"]] if k.get("lightcast_skill_id") else [],
                    "criticality": "Medium",
                    "frequency": "Monthly",
                    "validations": [],
                }
            )
        save(s, pid, "task_list", {"duties": duties, "origin": tl["origin"]}, who(request), f"Task list saved by {who(request)}.", "define")
    return back(url, msg="Task list saved. Changed tasks need employer validation again.")


@router.post("/p/{pid}/method/tasks/validate")
async def tasks_validate(request: Request, pid: int):
    url = f"/p/{pid}/skills?tab=tasks"
    if r := deny(request, "employers.record", url):
        return r
    f = await _form(request)
    emp, dec, note = f.get("employer", "").strip(), f.get("decision", "validated"), f.get("note", "").strip()
    if not emp:
        return back(url, err="Name the employer who reviewed the tasks.")
    if dec not in ("validated", "revise", "remove"):
        dec = "validated"
    from ...method.noncredit import tasks

    with locked(pid) as s:
        P = Program(s, pid, methodology.for_program(s, pid))
        tl = tasks(P)
        duties = json.loads(json.dumps(tl["duties"]))
        sel = {k[4:] for k, v in f.items() if k.startswith("sel_") and v == "on"}
        n = 0
        for du in duties:
            for t in du["tasks"]:
                if f.get("all") == "on" or t["task_id"] in sel:
                    t["validations"] = [v for v in t.get("validations", []) if v["employer"] != emp] + [
                        {"employer": emp, "decision": dec, "note": note, **stamp(who(request), role(request))}
                    ]
                    n += 1
        if not n:
            return back(url, err="Select the tasks the employer reviewed, or choose all tasks.")
        save(s, pid, "task_list", {"duties": duties, "origin": tl["origin"]}, who(request), f"Employer validation recorded: {emp}, {dec}, {n} tasks, by {who(request)}.", "define")
    return back(url, msg=f"Recorded {emp}: {dec} for {n} tasks.")


# ---------------------------------------------------------------- whole-task sequence, clock hours, interaction plan
@router.post("/p/{pid}/method/sequence/{module_id}")
async def sequence_save(request: Request, pid: int, module_id: str):
    url = f"/p/{pid}/design?tab=sequence"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        d = saved(s, pid, "sequence") or {"modules": {}}
        mods = dict(d.get("modules", {}))
        mods[module_id] = {k: f[k].strip() for k in ("learning_task", "supporting", "procedure", "part_task") if f.get(k, "").strip()}
        save(s, pid, "sequence", {"modules": mods}, who(request), f"Whole-task sequence for Module {module_id} saved by {who(request)}.")
    return back(url + f"#m{module_id}", msg=f"Module {module_id} saved.")


@router.post("/p/{pid}/method/timemap")
async def timemap_save(request: Request, pid: int):
    """Clock-hour map or workload calculator rows, whichever the profile uses."""
    url = f"/p/{pid}/design?tab=timemap"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        prof = methodology.for_program(s, pid)
        kind = prof["design_templates"]["time_map"]
        key, fields = {"clock_hours": ("clock_hours", ("instruction", "practice", "assessment")), "workload": ("workload", ("activities", "reading", "faculty", "conference"))}.get(
            kind, (None, ())
        )
        if not key:
            return back(url, err="This profile uses a pacing guide; set expected effort in Mastery and retakes.")
        P = Program(s, pid, prof)
        rows = {}
        for c in P.courses:
            vals = {k: _num(f.get(f"{c['course_id']}_{k}"), None, 0, 200) for k in fields if f.get(f"{c['course_id']}_{k}", "") != ""}
            vals = {k: v for k, v in vals.items() if v is not None}
            if vals:
                rows[c["course_id"]] = vals
        data = {"rows": rows}
        if f.get("basis", "").strip():
            data["basis"] = f["basis"].strip()
        save(s, pid, key, data, who(request), f"{'Clock-hour map' if key == 'clock_hours' else 'Workload calculator'} saved by {who(request)}.")
    return back(url, msg="Saved.")


@router.post("/p/{pid}/method/equivalency")
async def equivalency_approve(request: Request, pid: int):
    url = f"/p/{pid}/design?tab=" + request.query_params.get("from", "timemap")
    if r := deny(request, "release.signoff", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        prof = methodology.for_program(s, pid)
        P = Program(s, pid, prof)
        if prof["design_templates"]["time_map"] == "pacing_guide":
            from ...method.cbe import pacing

            pg = pacing(P)
            total, ok, rows = pg["total"], pg["ok"], [{"competency": r["id"], "hours": r["hours"]} for r in pg["rows"]]
            basis = "Expected effort for a typical learner, allocated by the Modules that teach each competency"
        else:
            from ...method.credit import workload

            w = workload(P)
            total, ok, rows, basis = (
                w["total"],
                w["ok"],
                [{k: r[k] for k in ("course_id", "activities", "reading", "faculty", "conference", "total")} for r in w["rows"]],
                w["basis"],
            )
        if not ok:
            return back(url, err="Bring the hours into the credit-hour range before approving the equivalency record.")
        save(
            s,
            pid,
            "equivalency",
            {
                "total": total,
                "rows": rows,
                "basis": basis,
                "policy": prof.get("credit_hour_policy", {}).get("name", ""),
                "credits": P.credits(),
                "note": f.get("note", ""),
                "role": role(request),
                "by": who(request),
            },
            who(request),
            f"Equivalency record approved by {who(request)}: {total} hours for {P.credits():g} credits.",
        )
    return back(url, msg="Equivalency record approved and saved as release evidence.")


@router.post("/p/{pid}/method/interaction")
async def interaction_save(request: Request, pid: int):
    url = f"/p/{pid}/design?tab=interaction"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        P = Program(s, pid, methodology.for_program(s, pid))
        weeks = {c["course_id"]: [k for k, _ in TOUCH if f.get(f"{c['course_id']}_{k}") == "on"] for c in P.courses}
        save(
            s,
            pid,
            "interaction",
            {"weeks": weeks, "instructor": f.get("instructor", "Instructor of record").strip() or "Instructor of record"},
            who(request),
            f"Interaction plan saved by {who(request)}.",
        )
    return back(url, msg="Interaction plan saved.")


# ---------------------------------------------------------------- alignment, quality review, readiness, mastery
@router.post("/p/{pid}/method/alignment")
async def alignment_link(request: Request, pid: int):
    url = f"/p/{pid}/design?tab=alignment"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    n, aid = f.get("outcome", ""), f.get("assessment", "")
    with locked(pid) as s:
        d = saved(s, pid, "alignment") or {"links": {}}
        links = {k: list(v) for k, v in d.get("links", {}).items()}
        cur = set(links.get(n, []))
        if aid in cur:
            cur.discard(aid)
        elif aid:
            cur.add(aid)
        links[n] = sorted(cur)
        save(s, pid, "alignment", {"links": links}, who(request), f"Alignment: outcome {n} {'linked to' if aid in cur else 'unlinked from'} {aid} by {who(request)}.")
    return back(url, msg="Alignment updated.")


@router.post("/p/{pid}/method/quality_review")
async def quality_review_save(request: Request, pid: int):
    url = f"/p/{pid}/quality?tab=gate_check"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        d = saved(s, pid, "quality_review") or {}
        d = {k: v for k, v in d.items() if k not in ("saved_by", "saved_at")}
        if "standards" in f:
            items = [x.strip() for x in f["standards"].splitlines() if x.strip()]
            d["standards"], d["standards_name"], d["marks"] = (items or None), f.get("standards_name", "Client standards").strip(), {}
            what = f"Client quality standards loaded ({len(items)} items)" if items else "Quality review reset to the studio checklist"
        else:
            marks = dict(d.get("marks", {}))
            key, st = f.get("item", ""), f.get("status", "met")
            if st == "clear":
                marks.pop(key, None)
            else:
                marks[key] = {"status": "met" if st == "met" else "not met", "note": f.get("note", ""), **stamp(who(request), role(request))}
            d["marks"] = marks
            what = f"Quality review item {key} marked {st}"
        save(s, pid, "quality_review", d, who(request), f"{what} by {who(request)}.", "quality")
    return back(url, msg="Quality review updated.")


@router.post("/p/{pid}/method/readiness/{cid}")
async def readiness_save(request: Request, pid: int, cid: str):
    url = f"/p/{pid}/quality?tab=gate_check#{cid}"
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        d = saved(s, pid, "readiness") or {"criteria": {}}
        cr = dict(d.get("criteria", {}))
        if f.get("score") in ("", "auto", None):
            cr.pop(cid, None)
            what = "returned to the studio's score"
        else:
            cr[cid] = {
                "score": int(_num(f["score"], 0, 0, 3)),
                "evidence": f.get("evidence", "").strip(),
                "action": f.get("action", "").strip(),
                **stamp(who(request), role(request)),
            }
            what = f"set to {cr[cid]['score']}"
        save(s, pid, "readiness", {"criteria": cr}, who(request), f"Readiness criterion {cid} {what} by {who(request)}.", "quality")
    return back(url, msg=f"Criterion {cid} saved.")


@router.post("/p/{pid}/method/cbe")
async def cbe_save(request: Request, pid: int):
    url = f"/p/{pid}/" + request.query_params.get("back", "skills?tab=cbe")
    if r := deny(request, "method.edit", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        d = saved(s, pid, "cbe") or {}
        d = {k: v for k, v in d.items() if k not in ("saved_by", "saved_at")}
        if f.get("threshold"):
            d["threshold"] = int(_num(f["threshold"], 80, 50, 100))
        rt = dict(d.get("retakes", {}))
        for k in ("max", "versions", "wait_hours", "items_per_version"):
            if f.get(f"rt_{k}"):
                rt[k] = int(_num(f[f"rt_{k}"], 1, 0, 168))
        d["retakes"] = rt
        comp = dict(d.get("competencies", {}))
        for k, v in f.items():
            if k.startswith("thr_") and v:
                comp.setdefault(k[4:], {})["threshold"] = int(_num(v, 80, 50, 100))
            if k.startswith("st_") and v.strip():
                comp.setdefault(k[3:], {})["statement"] = v.strip()
        d["competencies"] = comp
        save(s, pid, "cbe", d, who(request), f"Competency and mastery settings saved by {who(request)}.")
    return back(url, msg="Mastery settings saved.")


@router.post("/p/{pid}/method/signoff")
async def gate_signoff(request: Request, pid: int):
    url = f"/p/{pid}/quality?tab=gate_check"
    if r := deny(request, "release.signoff", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        prof = methodology.for_program(s, pid)
        from ...method.gate import evaluate

        g = evaluate(Program(s, pid, prof))
        if f.get("clear") == "on":
            r0 = get_record(s, pid, "method", "gate_signoff")
            if r0:
                s.delete(r0)
            log(s, pid, who(request), "quality", f"Release checklist sign-off withdrawn by {who(request)}.")
            return back(url, msg="Sign-off withdrawn.")
        save(
            s,
            pid,
            "gate_signoff",
            {"role": role(request), "note": f.get("note", "").strip(), "passed": g["passed"], "total": g["total"], "profile": f"{prof['key']} v{prof['_version']}"},
            who(request),
            f"{prof['release_gate']} signed off by {who(request)} ({role(request)}): {g['passed']} of {g['total']} criteria met.",
            "quality",
        )
    return back(url, msg="Signed off.")


# ---------------------------------------------------------------- Crosswalk
@router.post("/p/{pid}/crosswalk/pair")
async def crosswalk_pair(request: Request, pid: int):
    url = f"/p/{pid}/trace?tab=crosswalk"
    if r := deny(request, "crosswalk.confirm", url):
        return r
    f = await _form(request)
    try:
        other = int(f.get("other", ""))
    except ValueError:
        return back(url, err="Choose the Program to pair with.")
    with locked(pid) as s:
        if other not in {c["id"] for c in cw.candidates(s, pid, methodology.for_program(s, pid))}:
            return back(url, err="Pair a noncredit Program with a credit course.")
        cw.set_pair(s, pid, other, who(request))
    return back(url, msg="Paired. Review the suggested matches and confirm each one.")


@router.post("/p/{pid}/crosswalk/decide")
async def crosswalk_decide(request: Request, pid: int):
    url = f"/p/{pid}/trace?tab=crosswalk"
    if r := deny(request, "crosswalk.confirm", url):
        return r
    f = await _form(request)
    with locked(pid) as s:
        p = cw.pair_ids(s, pid)
        if not p:
            return back(url, err="Pair the Programs first.")
        st = f.get("status", "confirmed")
        units = [f["unit"]] if f.get("unit") else []
        if f.get("all_suggested") == "on":
            m = cw.match(s, *p)
            units = [(r["cu"]["id"], r["best"]["nc"]["id"]) for r in m["rows"] if r["status"] == "suggested"]
            for u, c in units:
                cw.decide(s, p[0], p[1], u, c, "confirmed", who(request), role(request))
            return back(url, msg=f"Confirmed {len(units)} suggested pairings.")
        if not units or not f.get("competency"):
            return back(url, err="Choose the pairing to confirm or reject.")
        cw.decide(s, p[0], p[1], units[0], f["competency"], "rejected" if st == "rejected" else "confirmed", who(request), role(request))
    return back(url, msg="Pairing recorded.")


@router.post("/p/{pid}/crosswalk/sample")
async def crosswalk_sample(request: Request, pid: int):
    """Start the term-based CMIT 320 sample course and pair it with this noncredit sample Program."""
    url = f"/p/{pid}/trace?tab=crosswalk"
    if r := deny(request, "program.create", url):
        return r
    from ...config import SEED
    from ...programs import brief_from_fields, create_program

    brief, _, err = brief_from_fields(json.loads((SEED / "cmit320_credit.json").read_text("utf-8")))
    if err:
        return back(url, err=err)
    brief["sample_pairing"] = True
    cr = create_program(brief)
    with locked(pid) as s:
        cw.set_pair(s, pid, cr, who(request))
    return back(url, msg="CMIT 320 (credit, term-based) started from its outcomes and paired. Matches fill in as its skills map is drafted.")


@router.get("/p/{pid}/crosswalk/articulation.csv")
def articulation_csv(request: Request, pid: int):
    with session() as s:
        p = cw.pair_ids(s, pid)
        if not p:
            return Response("No Crosswalk for this Program.", status_code=404)
        a = cw.articulation(s, *p)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        ["Competency", "Matched outcome", "Skill overlap percent", "Level", "Noncredit evidence", "Credit evidence", "Clock hours", "Credits (45 hours each)", "Confirmed by"]
    )
    for r in a["rows"]:
        w.writerow([r["competency"], r["outcome"], r["overlap"], r["level"], r["evidence_nc"], r["evidence_cr"], r["hours"], r["credits"], r["by"]])
    w.writerow([])
    w.writerow([a["line"]])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="articulation-{p[0]}-{p[1]}.csv"'})
