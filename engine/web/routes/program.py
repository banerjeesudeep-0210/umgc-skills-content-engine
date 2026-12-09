"""Program Overview and Setup (Statement of Work, specification, team, schedule)."""

from __future__ import annotations

import json
from collections import Counter

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from ... import auth, config, methodology, rbac, studio
from ... import spec as specmod
from ...board import BOARD, live_status
from ...db import Event, Gate, Program, get_record, list_records, locked, log, put_record, session
from ...orchestrator import advance
from ...programs import autopilot_step
from ..core import back, deny, ppage, tab_of, who

router = APIRouter()


@router.get("/p/{pid}", response_class=HTMLResponse)
def overview(request: Request, pid: int):
    with session() as s:
        p = s.get(Program, pid)
        if not p:
            return Response("Program not found", status_code=404)
        gates = list(s.query(Gate).filter(Gate.program_id == pid, Gate.kind != "validation").order_by(Gate.id))
        events = list(s.query(Event).filter(Event.program_id == pid).order_by(Event.id.desc()).limit(25))
        assets = [r.data for r in list_records(s, pid, "asset")]
        sp = specmod.get_spec(s, pid)
        ms = specmod.milestones(sp, (get_record(s, pid, "schedule").data.get("overrides") if get_record(s, pid, "schedule") else None))
        live = live_status(s, pid, p)
        dels = specmod.deliverables(s, pid)
    states = Counter(a.get("state") for a in assets)
    return ppage(
        request,
        pid,
        "overview",
        "overview.html",
        gates=gates,
        events=events,
        states=states,
        n_assets=len(assets),
        spec=sp,
        ms=ms,
        BOARD=BOARD,
        live=live,
        dels=dels,
        total_hours=specmod.total_hours(sp),
    )


@router.post("/p/{pid}/pause")
def pause(request: Request, pid: int):
    if r := deny(request, "program.pause", f"/p/{pid}"):
        return r
    with session() as s:
        p = s.get(Program, pid)
        p.status = "running" if p.status == "paused" else "paused"
        log(s, pid, who(request), "setup", f"Program {p.status} by {who(request)}.")
    advance(pid)
    return back(f"/p/{pid}")


@router.post("/p/{pid}/autopilot")
def autopilot(request: Request, pid: int):
    if not config.DEMO_FEATURES:
        return back(f"/p/{pid}", err="Sandbox fast-forward is turned off on this installation.")
    if r := deny(request, "autopilot", f"/p/{pid}"):
        return r
    n = autopilot_step(pid, f"{who(request)} (sandbox fast-forward)")
    return back(f"/p/{pid}", msg=f"Autopilot recorded {n} decision(s). Gates with blocking findings were returned for revision.")


@router.get("/p/{pid}/setup", response_class=HTMLResponse)
def setup(request: Request, pid: int):
    tab = tab_of(request, "setup")
    with session() as s:
        sp = specmod.get_spec(s, pid)
        tm = studio.team(s, pid)
        sched = get_record(s, pid, "schedule")
        ov = sched.data.get("overrides", {}) if sched else {}
        bp = get_record(s, pid, "blueprint")
        dels = specmod.deliverables(s, pid)
        prof = methodology.for_program(s, pid)
        alts = [x for x in methodology.all_latest(s) if x["program_type"] == prof["program_type"]]
        prof_locked = methodology.is_locked(s, pid)
    users = [u for u in auth.all_users(active_only=True)]
    return ppage(
        request,
        pid,
        "setup",
        "setup.html",
        tab=tab,
        spec=sp,
        team=tm,
        ms=specmod.milestones(sp, ov),
        overrides=ov,
        users=users,
        total_hours=specmod.total_hours(sp),
        completion=specmod.completion_definition(sp),
        has_bp=bool(bp),
        dels=dels,
        alts=alts,
        prof_locked=prof_locked,
    )


@router.post("/p/{pid}/setup/methodology")
async def setup_methodology(request: Request, pid: int):
    """Change the methodology profile within the same program type. After Gate 1 a reason is required and audited."""
    url = f"/p/{pid}/setup?tab=methodology"
    if r := deny(request, "program.setup", url):
        return r
    f = dict((await request.form()).items())
    key, reason = f.get("profile", ""), f.get("reason", "").strip()
    with locked(pid) as s:
        p = s.get(Program, pid)
        cur = methodology.definition(s, p)
        new = methodology.SEED_BY_KEY.get(key)
        if not new or new["program_type"] != cur["program_type"]:
            return back(url, err="Choose a profile for the same program type. A noncredit Program and a credit course are created separately.")
        if methodology.is_locked(s, pid) and not reason:
            return back(url, err="The profile is locked at Gate 1. Give a reason for the change; it goes into the audit log.")
        if key == cur["key"]:
            return back(url, msg="No change.")
        methodology.assign(s, p, key, who(request), reason)
        if new["program_type"] == "credit":
            cbe = key == "credit_cbe"
            b = json.loads(json.dumps(p.brief))
            b.setdefault("credit", {})["competency_based"] = cbe
            p.brief = b
            sp = json.loads(json.dumps(specmod.get_spec(s, pid)))
            sp["program"].setdefault("credit", {})["competency_based"] = cbe
            put_record(s, pid, "spec", "main", sp, status="set", bump=True)
    return back(url, msg=f"Methodology profile set to {new['name']}.")


@router.post("/p/{pid}/setup/spec")
async def setup_spec(request: Request, pid: int):
    url = f"/p/{pid}/setup?tab=spec"
    if r := deny(request, "program.setup", url):
        return r
    f = dict((await request.form()).items())
    with locked(pid) as s:
        sp = json.loads(json.dumps(specmod.get_spec(s, pid)))
        to, pr = sp["task_order"], sp["program"]
        for k in ("number", "start_date", "approval_authority", "sme_model", "background"):
            if k in f:
                to[k] = f[k].strip()
        for k in ("review_window_days", "acceptance_days", "recurring_months"):
            if f.get(k):
                to[k] = int(f[k])
        for k in ("subject_area", "occupation", "lot_occupation", "lot_specialized", "credential", "audience", "required_modules", "assessment_requirements", "placement_source"):
            if k in f:
                pr[k] = f[k].strip()
        if "region_state" in f:
            pr["region_state"] = f["region_state"].strip().upper()[:2]
        try:
            pr["duration_weeks"] = max(1, min(52, int(f.get("duration_weeks") or pr["duration_weeks"])))
            pr["weekly_hours"] = max(1.0, min(60.0, float(f.get("weekly_hours") or pr["weekly_hours"])))
            pr["courses"] = max(1, min(30, int(f.get("courses") or pr["courses"])))
            pr["pass_mark"] = int(f.get("pass_mark") or pr["pass_mark"])
            pr["attempts"] = int(f.get("attempts") or pr["attempts"])
        except ValueError:
            return back(url, err="Duration, hours, Courses, pass mark and attempts must be numbers.")
        pr["capstone"] = f.get("capstone") == "yes"
        sp["attributes"] = [a.strip() for a in f.get("attributes", ", ".join(sp.get("attributes", []))).split(",") if a.strip()]
        put_record(s, pid, "spec", "main", sp, status="set", bump=True)
        p = s.get(Program, pid)
        b = dict(p.brief)
        b.update({"duration_weeks": pr["duration_weeks"], "weekly_hours": pr["weekly_hours"], "courses": pr["courses"], "credential": pr["credential"]})
        p.brief = b
        log(s, pid, who(request), "setup", f"Program specification saved: {pr['duration_weeks']} weeks, {pr['weekly_hours']} hours a week, {pr['courses']} Courses.")
        has_bp = bool(get_record(s, pid, "blueprint"))
    msg = "Specification saved."
    if has_bp:
        msg += " The Blueprint already exists: regenerate it in Design Studio > Gate 2 to apply a new duration."
    return back(url, msg=msg)


@router.post("/p/{pid}/setup/team")
async def setup_team(request: Request, pid: int):
    url = f"/p/{pid}/setup?tab=team"
    if r := deny(request, "team.edit", url):
        return r
    f = await request.form()
    members = []
    for i in range(0, 60):
        nm = (f.get(f"m{i}_name") or "").strip()
        if not nm or f.get(f"m{i}_remove"):
            continue
        rl = f.get(f"m{i}_role") or rbac.SME
        members.append(
            {
                "name": nm,
                "role": rl,
                "org": rbac.org_of(rl),
                "expertise": (f.get(f"m{i}_expertise") or "").strip(),
                "credentials": (f.get(f"m{i}_credentials") or "").strip(),
                "years": (f.get(f"m{i}_years") or "").strip(),
                "courses": [c.strip() for c in (f.get(f"m{i}_courses") or "").split(",") if c.strip()],
                "location": (f.get(f"m{i}_location") or "").strip(),
                "username": (f.get(f"m{i}_username") or "").strip(),
            }
        )
    studio.save_team(pid, members, who(request))
    return back(url, msg=f"Team saved ({len(members)} people).")


@router.post("/p/{pid}/setup/schedule")
async def setup_schedule(request: Request, pid: int):
    url = f"/p/{pid}/setup?tab=schedule"
    if r := deny(request, "program.setup", url):
        return r
    f = dict((await request.form()).items())
    ov = {k[3:]: v for k, v in f.items() if k.startswith("ms_") and v}
    with locked(pid) as s:
        put_record(s, pid, "schedule", "main", {"overrides": ov})
        log(s, pid, who(request), "setup", f"Milestone dates updated ({len(ov)} set by hand).")
    return back(url, msg="Schedule saved.")


@router.get("/p/{pid}/setup/milestones.csv")
def milestones_csv(pid: int):
    import csv
    import io

    with session() as s:
        sp = specmod.get_spec(s, pid)
        sched = get_record(s, pid, "schedule")
        ms = specmod.milestones(sp, sched.data.get("overrides") if sched else None)
        dels = specmod.deliverables(s, pid)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Type", "Code", "Name", "Due", "Status", "Owner"])
    for m in ms:
        w.writerow(["Milestone", m["code"], m["name"], m["due"], "", "Magic Project Manager"])
    for d in dels:
        w.writerow(["Deliverable", d["code"], d["name"], d["due"], d["status"], "Magic Project Manager"])
    return Response(buf.getvalue().encode(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="Schedule - Program {pid} (Smartsheet import).csv"'})
