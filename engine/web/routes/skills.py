"""Skills Studio: sources, skills map, competencies, employer validation, Gate 1."""

from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse

from ... import edits, methodology, outcomes, sources
from ... import spec as specmod
from ...db import Gate, Program, get_record, list_records, locked, log, put_record, session
from ...orchestrator import decide_gate
from ..core import back, claim, deny, grid_spec, ppage, role, tab_of, who

router = APIRouter()


@router.post("/p/{pid}/outcomes")
def save_outcomes(request: Request, pid: int, course_outcomes: str = Form(""), program_outcomes: str = Form("")):
    """Faculty own the outcome wording. Saving records who changed it; the studio re-checks and Lightcast re-tags."""
    url = f"/p/{pid}/skills?tab=outcomes"
    if r := deny(request, "skills.edit", url):
        return r
    with locked(pid) as s:
        sp = json.loads(json.dumps(specmod.get_spec(s, pid)))
        cr = sp["program"].setdefault("credit", {})
        cr["course_outcomes"] = [x.strip() for x in course_outcomes.splitlines() if x.strip()]
        cr["program_outcomes"] = [x.strip() for x in program_outcomes.splitlines() if x.strip()]
        put_record(s, pid, "spec", "main", sp)
        log(s, pid, who(request), "define", f"Course outcomes saved ({len(cr['course_outcomes'])}) by {who(request)}.")
    return back(url, msg="Outcomes saved. Re-run extraction from Sources to refresh the Lightcast skill tags.")


@router.get("/p/{pid}/skills", response_class=HTMLResponse)
def skills(request: Request, pid: int):
    with session() as s:
        sp = specmod.get_spec(s, pid)
        profile = methodology.for_program(s, pid)
    tab = tab_of(request, "skills", profile)
    with session() as s:
        smr = get_record(s, pid, "skills_map")
        sm = smr.data if smr else None
        bp = get_record(s, pid, "blueprint")
        lock = edits.lock_state(s, pid, "skills")
        gates = {g.gate_key: g for g in s.query(Gate).filter(Gate.program_id == pid, Gate.gate_key.in_(["magic.employers", "client.skills_map"]))}
        srcs = [r.data for r in list_records(s, pid, "source")]
        brief_srcs = s.get(Program, pid).brief.get("sources", [])
        pack = sources.source_pack(s, pid)
        grid = None
        if sm and tab == "map":
            comp_ids = [c["competency_id"] for c in sm.get("competencies", [])]
            grid = grid_spec(request, s, pid, "skills", smr, edits.skill_columns(comp_ids), edits.skills_rows(sm), "skills.edit", lock["locked"])
        elif sm and tab == "competencies":
            grid = grid_spec(request, s, pid, "comps", smr, edits.COMP_COLUMNS, edits.comp_rows(sm), "skills.edit", lock["locked"])
        oc = None
        if tab == "outcomes":
            cr = sp["program"].get("credit") or {}
            oc = {"credit": cr, "checks": outcomes.check(cr.get("course_outcomes", []), cr.get("program_outcomes", []), sm)}
    claim(request, grid)
    return ppage(
        request,
        pid,
        "skills",
        "skills.html",
        tab=tab,
        oc=oc,
        spec=sp,
        sm=sm,
        tm=(bp.data.get("trace_matrix", {}) if bp else {}),
        lock=lock,
        gates=gates,
        srcs=srcs,
        brief_srcs=brief_srcs,
        pack_version=sources.pack_version(pack),
        grid=grid,
    )


@router.post("/p/{pid}/skills/reopen")
def skills_reopen(request: Request, pid: int, what: str = Form(...), note: str = Form("")):
    perm = {"skills": "skills.reopen", "outline": "outline.approve"}.get(what, "blueprint.reopen")
    url = {"skills": f"/p/{pid}/skills?tab=map", "outline": f"/p/{pid}/develop?tab=outline"}.get(what, f"/p/{pid}/design?tab=courses")
    if r := deny(request, perm, url):
        return r
    err = edits.reopen(pid, what, who(request), note)
    return back(url, msg="" if err else "Reopened for edits. The client gate opens again for a fresh decision.", err=err)


@router.post("/p/{pid}/employers")
def employers(
    request: Request,
    pid: int,
    e1: str = Form(""),
    e2: str = Form(""),
    e3: str = Form(""),
    e1_who: str = Form(""),
    e2_who: str = Form(""),
    e3_who: str = Form(""),
    notes: str = Form(""),
):
    url = f"/p/{pid}/skills?tab=validation"
    if r := deny(request, "employers.record", url):
        return r
    names = [e for e in (e1, e2, e3) if e.strip()]
    if len(names) < 3:
        return back(url, err="Record three validating employers.")
    with locked(pid) as s:
        rec = get_record(s, pid, "skills_map")
        d = dict(rec.data)
        d["employers"] = names
        d["employer_detail"] = [{"employer": e, "reviewer": w} for e, w in zip((e1, e2, e3), (e1_who, e2_who, e3_who), strict=False) if e.strip()]
        d["employer_notes"] = notes
        rec.data = d
    err = decide_gate(pid, "magic.employers", "approve", who(request), "Validated by: " + "; ".join(names) + (f". {notes}" if notes else ""), role=role(request))
    return back(url, msg="" if err else "Employer validation recorded. Gate 1 goes to client.", err=err)


@router.post("/p/{pid}/gate")
def gate_decide(request: Request, pid: int, gate_key: str = Form(...), decision: str = Form(...), note: str = Form(""), back_: str = Form("", alias="back")):
    url = back_ or f"/p/{pid}"
    err = decide_gate(pid, gate_key, decision, who(request), note, role=role(request) or "none")
    return back(url, msg="" if err else ("Approved." if decision == "approve" else "Returned with your note."), err=err)


# sources
@router.post("/p/{pid}/sources/upload")
async def source_upload(
    request: Request, pid: int, files: list[UploadFile] = File(...), source_type: str = Form("Client material"), owner: str = Form("Client"), license_note: str = Form("")
):
    url = f"/p/{pid}/skills?tab=sources"
    if r := deny(request, "source.upload", url):
        return r
    keys, errs = [], []
    for f in files:
        data = await f.read()
        try:
            text, kind = sources.extract_text(f.filename or "upload.txt", data)
        except Exception as e:
            errs.append(f"{f.filename}: {type(e).__name__}")
            continue
        if not text.strip():
            errs.append(f"{f.filename}: no readable text (scanned PDF?)")
            continue
        keys.append(sources.add_source(pid, f.filename, source_type, text, f.filename, kind, owner, license_note, who(request)))
    return back(url, msg=f"Uploaded {', '.join(keys)}; the ingest worker is tagging them to Lightcast skills." if keys else "", err="; ".join(errs))


@router.post("/p/{pid}/sources/paste")
def source_paste(
    request: Request, pid: int, title: str = Form(...), text: str = Form(...), source_type: str = Form("SME reference"), owner: str = Form("Magic"), license_note: str = Form("")
):
    url = f"/p/{pid}/skills?tab=sources"
    if r := deny(request, "source.upload", url):
        return r
    k = sources.add_source(pid, title, source_type, text, title + ".txt", "text", owner, license_note, who(request))
    return back(url, msg=f"Source {k} queued for ingest")


@router.get("/p/{pid}/sources/{key}", response_class=HTMLResponse)
def source_view(request: Request, pid: int, key: str):
    with session() as s:
        r = get_record(s, pid, "source", key)
        d = r.data if r else None
    if not d:
        return back(f"/p/{pid}/skills?tab=sources", err="Source not found")
    return ppage(request, pid, "skills", "source.html", tab="sources", src=d)


@router.post("/p/{pid}/sources/{key}/decide")
def source_decide(request: Request, pid: int, key: str, decision: str = Form(...), note: str = Form("")):
    url = f"/p/{pid}/sources/{key}"
    if r := deny(request, "source.approve", url):
        return r
    err = sources.decide_source(pid, key, decision, who(request), role(request), note)
    return back(url, msg="" if err else "Decision recorded. The source pack version changed.", err=err)
