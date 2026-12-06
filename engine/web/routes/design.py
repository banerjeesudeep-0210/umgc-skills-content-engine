"""Design Studio: Blueprint grids, coverage, Gate 2; outline redraft."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from ... import edits, library
from ... import spec as specmod
from ...db import Gate, Job, get_record, list_records, locked, log, now, put_record, session
from ...orchestrator import advance
from ..core import back, claim, deny, grid_spec, ppage, role, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/design", response_class=HTMLResponse)
def design(request: Request, pid: int):
    tab = tab_of(request, "design")
    with session() as s:
        bpr = get_record(s, pid, "blueprint")
        bp = bpr.data if bpr else None
        sm = get_record(s, pid, "skills_map")
        sm = sm.data if sm else None
        lock = edits.lock_state(s, pid, "blueprint")
        gate = s.query(Gate).filter(Gate.program_id == pid, Gate.gate_key == "client.blueprint").first()
        sp = specmod.get_spec(s, pid)
        grid = None
        if bp:
            cids = [c["course_id"] for c in bp["courses"]]
            g = {
                "courses": (edits.COURSE_COLUMNS, edits.course_rows(bp)),
                "modules": (edits.module_columns(cids), edits.module_rows(bp)),
                "objectives": (edits.OBJ_COLUMNS, edits.obj_rows(bp)),
                "assessments": (edits.assess_columns(cids), edits.assess_rows(bp)),
            }.get(tab)
            if g:
                grid = grid_spec(request, s, pid, f"bp-{tab}", bpr, g[0], g[1], "blueprint.edit", lock["locked"])
        reuse = None
        if tab == "reuse" and sm:
            m = library.matches(s, pid)
            links = {r.key: r.data for r in list_records(s, pid, "reuse")}
            sel = request.query_params.get("skill") or next((x["skill_id"] for x in m if x["match"]), m[0]["skill_id"] if m else None)
            f = request.query_params.get("f", "")
            reuse = {
                "rows": [x for x in m if not f or (x["recommendation"].startswith(f))],
                "all": m,
                "f": f,
                "sel": next((x for x in m if x["skill_id"] == sel), None),
                "links": links,
                "updates": library.updates(s, pid),
                "covered": sum(1 for x in m if x["match"] and x["recommendation"] != "Build new"),
                "as_is": sum(1 for x in m if x["recommendation"] == "Reuse as is"),
                "adapt": sum(1 for x in m if x["recommendation"].startswith("Adapt")),
            }
            if reuse["sel"] and reuse["sel"]["match"] and bp:
                reuse["targets"] = [(mm["module_id"], mm["title"]) for c in bp["courses"] for mm in c["modules"] if reuse["sel"]["skill_id"] in mm.get("skill_ids", [])] or [
                    (mm["module_id"], mm["title"]) for c in bp["courses"] for mm in c["modules"]
                ]
        cov = coverage_gaps(bp, sm) if tab == "coverage" and bp and sm else None
    claim(request, grid)
    return ppage(
        request,
        pid,
        "design",
        "design.html",
        tab=tab,
        bp=bp,
        sm=sm,
        lock=lock,
        gate=gate,
        grid=grid,
        spec=sp,
        total_hours=specmod.total_hours(sp),
        completion=specmod.completion_definition(sp),
        reuse=reuse,
        cov=cov,
    )


def coverage_gaps(bp, sm):
    """Skills that fail a coverage rule, with a suggested fix a person can apply in the assessments grid."""
    skills = {k["skill_id"]: k for k in sm["skills"]}
    out = []
    for r in bp["coverage"]["rules"]:
        for sk in r["failures"]:
            k = skills.get(sk)
            if not k:
                continue
            measured = [a for a in bp["assessments"] if sk in a.get("measured", [])]
            perf = [a for a in measured if a.get("performance_task") or a["type"] in ("lab", "capstone", "applied exercise")]
            taught = [m["module_id"] for c in bp["courses"] for m in c["modules"] if sk in m.get("skill_ids", [])]
            course = next((c["course_id"] for c in bp["courses"] for m in c["modules"] if sk in m.get("skill_ids", [])), None)
            lab = next((a for a in bp["assessments"] if a["course_id"] == course and a["type"] in ("lab", "applied exercise")), None)
            if not perf and lab:
                fix = f"Measure {sk} in {lab['assessment_id']} {lab['name']} with a rubric row on applying {k['name']}."
            elif len(measured) < 2:
                fix = f"Add {sk} to the knowledge check of {course or 'the Course that teaches it'}."
            else:
                fix = "Review the rule with the Instructional Designer."
            out.append(
                {
                    "skill_id": sk,
                    "name": k.get("lightcast_skill_name") or k["name"],
                    "tier": k.get("tier"),
                    "rule": r["rule"],
                    "assessed": len(measured),
                    "performance": bool(perf),
                    "taught": taught,
                    "fix": fix,
                }
            )
    return out


@router.post("/p/{pid}/reuse/plan")
def reuse_plan(request: Request, pid: int, skill_id: str = Form(...), decision: str = Form(...)):
    url = f"/p/{pid}/design?tab=reuse&skill={skill_id}"
    if r := deny(request, "blueprint.edit", url):
        return r
    with locked(pid) as s:
        library.set_plan(s, pid, skill_id, decision, who(request))
    return back(url, msg=f"Plan for {skill_id}: {decision}. It goes to Gate 2 with the rest of the Blueprint.")


@router.post("/p/{pid}/reuse/pull")
def reuse_pull(
    request: Request,
    pid: int,
    target: str = Form(...),
    source_program: int = Form(...),
    source_ref: str = Form(...),
    kind: str = Form("Module"),
    mode: str = Form("link"),
    skill_id: str = Form(""),
):
    url = f"/p/{pid}/design?tab=reuse&skill={skill_id}"
    if r := deny(request, "content.edit", url):
        return r
    if mode not in ("link", "copy"):
        return back(url, err="Choose link or copy.")
    with locked(pid) as s:
        err, chk = library.pull(s, pid, target, source_program, source_ref, kind, mode, who(request), role(request))
        if not err and skill_id:
            library.set_plan(s, pid, skill_id, "Reuse, linked" if mode == "link" else "Copy and adapt", who(request))
    if err:
        return back(url, err=err)
    return back(url, msg=f"Pulled into {target} ({'linked' if mode == 'link' else 'copy to adapt'}). Review the checks below.")


@router.post("/p/{pid}/design/regenerate")
def design_regen(request: Request, pid: int):
    url = f"/p/{pid}/design?tab=gate"
    if r := deny(request, "blueprint.edit", url):
        return r
    with locked(pid) as s:
        if edits.lock_state(s, pid, "blueprint")["locked"]:
            return back(url, err="The Blueprint is approved. Reopen it before regenerating.")
        n = s.query(Job).filter(Job.program_id == pid, Job.task == "design.blueprint").count()
        bp = get_record(s, pid, "blueprint")
        if bp:
            edits.snapshot(s, pid, "blueprint", bp.data, who(request), note="Before regeneration")
            s.delete(bp)
        for j in s.query(Job).filter(Job.program_id == pid, Job.task.in_(["design.blueprint", "design.outline"])):
            j.dedupe_key = f"{j.dedupe_key}:old{n}"
        _clear_outline(s, pid, who(request))
        put_record(s, pid, "llm_regen", "design.blueprint", {"by": who(request)})
        log(s, pid, who(request), "design", "Blueprint regeneration requested from the current specification and skills map.")
    advance(pid)
    return back(url, msg="Blueprint regeneration queued on the design worker.")


def _clear_outline(s, pid, by):
    ol = get_record(s, pid, "outline")
    if ol:
        edits.snapshot(s, pid, "outline", ol.data, by, note="Before redraft")
        s.delete(ol)
    for g in s.query(Gate).filter(Gate.program_id == pid, Gate.gate_key == "magic.outline"):
        g.gate_key = f"magic.outline:superseded:{int(now().timestamp())}"
        if g.status == "pending":
            g.status = "returned"


@router.post("/p/{pid}/outline/redraft")
def outline_redraft(request: Request, pid: int):
    url = f"/p/{pid}/develop?tab=outline"
    if r := deny(request, "outline.approve", url):
        return r
    with locked(pid) as s:
        if edits.lock_state(s, pid, "outline")["locked"]:
            return back(url, err="The outline is approved. Reopen it before redrafting.")
        n = s.query(Job).filter(Job.program_id == pid, Job.task == "design.outline").count()
        for j in s.query(Job).filter(Job.program_id == pid, Job.task == "design.outline"):
            j.dedupe_key = f"{j.dedupe_key}:old{n}"
        _clear_outline(s, pid, who(request))
        log(s, pid, who(request), "build", "Module outline redraft requested from the current Blueprint.")
    advance(pid)
    return back(url, msg="Outline redraft queued on the design worker.")
