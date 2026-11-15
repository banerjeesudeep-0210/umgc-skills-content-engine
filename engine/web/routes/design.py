"""Design Studio: Blueprint grids, coverage, Gate 2; outline redraft."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ... import edits
from ... import spec as specmod
from ...db import Gate, Job, get_record, locked, log, now, session
from ...orchestrator import advance
from ..core import back, claim, deny, grid_spec, ppage, tab_of, who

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
    )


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
