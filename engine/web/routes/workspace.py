"""Workspace: Programs portfolio, New Program, My work, AI governance, Admin."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select

from ... import analytics, auth, governance, library, methodology, rbac
from ... import spec as specmod
from ...db import Gate, Job, Program, User, WorkerBeat, get_record, list_records, log, now, session
from ...orchestrator import advance
from ...programs import brief_from_fields, create_program, sample_brief
from ...queue import retry_failed
from .. import charts
from ..core import U, back, can, deny, next_step, page, role, visible_program_ids, who

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    rows = []
    vis = visible_program_ids(U(request))
    with session() as s:
        for p in s.execute(select(Program).order_by(Program.id.desc())).scalars():
            if vis is not None and p.id not in vis:
                continue
            sp = specmod.get_spec(s, p.id)
            ms = [m for m in specmod.milestones(sp) if m["due"] >= now().date().isoformat() and not _ms_reached(p.stage, m["code"])]
            rows.append(
                {
                    "p": p,
                    "spec": sp,
                    "next_ms": ms[0] if ms else None,
                    "nxt": next_step(s, p, role(request)),
                    "client": s.query(Gate).filter(Gate.program_id == p.id, Gate.status == "pending", Gate.kind != "validation").count(),
                    "val": s.query(Gate).filter(Gate.program_id == p.id, Gate.status == "pending", Gate.kind == "validation").count(),
                }
            )
    queue = work_rows(U(request))
    has_sample = any((r["p"].brief or {}).get("showcase_key") for r in rows)
    return page(request, "home.html", section="programs", rows=rows, queue=queue[:5], queue_n=len(queue), has_sample=has_sample)


_MS_STAGE = {"M1": 1, "M1b": 2, "M2": 3, "M3": 3, "M4": 4, "M5": 5}  # a milestone is passed once the Program is past this stage index


def _ms_reached(stage: str, code: str) -> bool:
    from ...orchestrator import STAGES

    keys = [k for k, _ in STAGES]
    return stage in keys and keys.index(stage) >= _MS_STAGE.get(code, 99)


@router.get("/programs/new", response_class=HTMLResponse)
def new_form(request: Request):
    if not can(request, "program.create"):
        return back("/", err="Your role cannot create Programs.")
    with session() as s:
        profiles = methodology.all_latest(s)
    return page(request, "new.html", section="programs", sample=sample_brief(), profiles=profiles)


@router.post("/programs/sample")
def start_sample(request: Request):
    if r := deny(request, "program.create", "/"):
        return r
    pid = create_program(sample_brief())
    return back(f"/p/{pid}", msg="Sample Program started (5 Courses, 10 weeks, 5 learner hours a week). Workers are drafting the skills map.")


@router.post("/programs/new")
async def new_submit(request: Request):
    if r := deny(request, "program.create", "/programs/new"):
        return r
    f = dict((await request.form()).items())
    b, prof, err = brief_from_fields(f)
    if err:
        return back("/programs/new", err=err)
    ptype = b["program_type"]
    weeks, hours, courses = b["duration_weeks"], b["weekly_hours"], b["courses"]
    pid = create_program(b)
    with session() as s:
        log(s, pid, who(request), "setup", f"{dict(specmod.PROGRAM_TYPES)[ptype]} created by {who(request)}: {weeks} weeks at {hours} hours a week, {courses} Courses.")
    if prof["entry_anchor"] == "outcomes":
        return back(
            f"/p/{pid}/skills?tab=outcomes",
            msg=f"{prof['name']} course created from its outcomes. Review the outcome checks; Lightcast is tagging the skills they contain.",
        )
    return back(f"/p/{pid}", msg="Program created. Add sources in Skills Studio; workers are drafting the skills map.")


WORK_ORDER = ["Decision", "Acceptance", "Returned to you", "Assigned", "Mention", "Ticket"]


def work_rows(u):
    """Everything waiting on this person across every Program they can see, most urgent kind first."""
    rows = []
    first = u.name.split(" ")[0].lower()
    with session() as s:
        vis = visible_program_ids(u)
        for p in s.execute(select(Program)).scalars():
            if vis is not None and p.id not in vis:
                continue
            for g in s.query(Gate).filter(Gate.program_id == p.id, Gate.status == "pending"):
                if rbac.can(u.role, rbac.gate_perm(g.kind, (g.evidence or {}).get("gate"))) and u.role != rbac.ADMIN:
                    rows.append({"kind": "Decision", "p": p, "text": g.label, "href": f"/p/{p.id}/develop?tab=reviews" if g.kind == "validation" else f"/p/{p.id}"})
            for a in list_records(s, p.id, "asset"):
                o = a.data.get("owners") or {}
                if u.name in (o.get("author"), o.get("sme"), o.get("reviewer")) and a.data.get("state") != "validated":
                    rows.append({"kind": "Assigned", "p": p, "text": f"{a.key} {a.data['title']} ({a.data.get('state')})", "href": f"/p/{p.id}/edit/{a.key}"})
                if a.data.get("state") == "author" and (a.data.get("draft") or {}).get("edited_by") == u.name:
                    rows.append({"kind": "Returned to you", "p": p, "text": f"{a.key}: {(a.data.get('draft') or {}).get('returned_note', '')}", "href": f"/p/{p.id}/edit/{a.key}"})
            for c in list_records(s, p.id, "comment"):
                d = c.data
                body = d["body"].lower()
                if d["status"] == "open" and ("@" + first in body or "@" + u.name.lower() in body or "@" + u.role.lower() in body or (u.role == rbac.SME and "@sme" in body)):
                    rows.append({"kind": "Mention", "p": p, "text": f"{d['by']} on {d['asset']}: {d['body'][:140]}", "href": f"/p/{p.id}/edit/{d['asset']}#comments"})
            if rbac.can(u.role, "ticket.routine") or rbac.can(u.role, "ticket.material"):
                for t in list_records(s, p.id, "ticket"):
                    if t.data["status"] == "proposed" and (t.data["change_class"] != "material" or rbac.can(u.role, "ticket.material")):
                        rows.append({"kind": "Ticket", "p": p, "text": f"{t.key}: {t.data['signal']} ({t.data['change_class']})", "href": f"/p/{p.id}/improve?tab=tickets"})
            if rbac.can(u.role, "deliverable.accept") and u.role != rbac.ADMIN:
                for d in specmod.deliverables(s, p.id):
                    if d["rounds"] and not d["rounds"][-1].get("decision"):
                        rows.append(
                            {"kind": "Acceptance", "p": p, "text": f"{d['code']} {d['name']} (due {d['rounds'][-1]['due']})", "href": f"/p/{p.id}/quality?tab=deliverables"}
                        )
    rows.sort(key=lambda r: WORK_ORDER.index(r["kind"]) if r["kind"] in WORK_ORDER else 99)
    return rows


@router.get("/work", response_class=HTMLResponse)
def my_work(request: Request):
    rows = work_rows(U(request))
    groups = [(k, [r for r in rows if r["kind"] == k]) for k in WORK_ORDER]
    return page(request, "work.html", section="work", rows=rows, groups=[(k, rs) for k, rs in groups if rs])


@router.get("/jump")
def jump(request: Request):
    """Every place a person can go, for the Jump to search: workspace pages, then each visible Program's sections and pages."""
    from ..core import SECTIONS, section_tabs

    u = U(request)
    out = [{"t": "Programs", "g": "Workspace", "h": "/"}, {"t": "My work", "g": "Workspace", "h": "/work"}]
    out += [{"t": "Portfolio", "g": "Workspace", "h": "/portfolio"}, {"t": "Library", "g": "Workspace", "h": "/library"}]
    out += [{"t": "AI governance", "g": "Workspace", "h": "/governance"}, {"t": "Account", "g": "Workspace", "h": "/account"}]
    if can(request, "users.manage"):
        out.append({"t": "Admin", "g": "Workspace", "h": "/admin"})
    vis = visible_program_ids(u)
    with session() as s:
        for p in s.execute(select(Program).order_by(Program.id.desc())).scalars():
            if vis is not None and p.id not in vis:
                continue
            prof = methodology.definition(s, p)
            for key, label, path, _n in SECTIONS:
                sl = methodology.section_label(prof, key, label)
                out.append({"t": sl, "g": p.name, "h": f"/p/{p.id}{path}"})
                if key == "learner":
                    out.append({"t": "Learner view (full screen)", "g": p.name, "s": sl, "h": f"/p/{p.id}/learn"})
                for k, tl in section_tabs(key, prof):
                    out.append({"t": tl, "g": p.name, "s": sl, "h": f"/p/{p.id}{path}?tab={k}"})
    return JSONResponse(out)


@router.get("/portfolio", response_class=HTMLResponse)
def portfolio(request: Request, type: str = ""):
    """Every Program at once: completion at 100 and 150 percent against the target, credentials, tickets, trend."""
    vis = visible_program_ids(U(request))
    rows, act, types = [], [], {}
    with session() as s:
        for p in s.execute(select(Program).order_by(Program.id)).scalars():
            if vis is not None and p.id not in vis:
                continue
            prof = methodology.definition(s, p)
            types[prof["key"]] = prof["short"]
            if type and prof["key"] != type:
                continue
            ms = sorted([r.data for r in list_records(s, p.id, "metrics")], key=lambda d: [int(x) for x in d["release"].split(".")])
            m = ms[-1] if ms else None
            rel = get_record(s, p.id, "release", p.release_version).data if p.release_version and get_record(s, p.id, "release", p.release_version) else {}
            gate = rel.get("release_gate")
            if p.release_version:  # live check, so the Portfolio and Quality and Release always agree
                try:
                    from ...method.gate import snapshot

                    gate = snapshot(s, p.id, methodology.for_program(s, p.id))
                except Exception:
                    pass
            so = get_record(s, p.id, "method", "gate_signoff")
            an = analytics.get(s, p.id) if m else None
            tickets = [t.data for t in list_records(s, p.id, "ticket")]
            c = (m or {}).get("completion", {})
            target = c.get("target_150_pct", 70)
            row = {
                "p": p,
                "type": prof["short"],
                "gate": gate,
                "gate_name": prof.get("release_gate", ""),
                "signed": bool(so),
                "learners": c.get("learners"),
                "w100": c.get("within_100_pct"),
                "w150": c.get("within_150_pct"),
                "target": target,
                "completers": c.get("completed"),
                "open": sum(1 for t in tickets if t["status"] == "proposed"),
                "trend": charts.spark([x["completion"]["within_150_pct"] for x in ms], target) if ms else None,
                "issues": (an or {}).get("summary", {}).get("issues", 0),
                "nxt": next_step(s, p, role(request)),
            }
            row["state"] = "Not live" if not m else ("Meets target" if (c.get("within_150_pct") or 0) >= target else "Below target")
            rows.append(row)
            for x in (an or {}).get("flagged", [])[:2]:
                if x["health"] == "issue":
                    act.append({"program": p, "node": x})
    live = [r for r in rows if r["learners"]]
    tot = sum(r["learners"] for r in live)
    k = {
        "programs": len(rows),
        "live": len(live),
        "learners": tot,
        "w150": round(sum(r["w150"] * r["learners"] for r in live) / tot, 1) if tot else None,
        "below": sum(1 for r in rows if r["state"] == "Below target"),
        "credentials": sum(r["completers"] or 0 for r in live),
        "open": sum(r["open"] for r in rows),
    }
    return page(request, "portfolio.html", section="portfolio", rows=rows, k=k, act=act, types=types, type=type)


@router.get("/library", response_class=HTMLResponse)
def library_page(request: Request, q: str = "", kind: str = "", program: str = "", health: str = "", item: str = ""):
    vis = visible_program_ids(U(request))
    with session() as s:
        rows = library.index(s, vis)
        found, also = library.search(rows, q, kind, program, health)
        progs = [p for p in s.execute(select(Program).order_by(Program.id)).scalars() if vis is None or p.id in vis]
    sel = next((r for r in found if f"{r['program_id']}:{r['ref']}" == item), found[0] if found else None)
    facets = {"kind": {}, "program": {}, "health": {}}
    for r in rows:
        facets["kind"][r["kind"]] = facets["kind"].get(r["kind"], 0) + 1
        facets["program"][(str(r["program_id"]), r["program"])] = facets["program"].get((str(r["program_id"]), r["program"]), 0) + 1
        facets["health"][r["health"]] = facets["health"].get(r["health"], 0) + 1
    return page(
        request, "library.html", section="library", rows=found, also=also, q=q, kind=kind, program=program, health=health, sel=sel, facets=facets, progs=progs, total=len(rows)
    )


@router.get("/library.csv")
def library_csv(request: Request, q: str = "", kind: str = "", program: str = "", health: str = ""):
    """The Library as a spreadsheet, with the same search and filters as the page."""
    import csv
    import io

    from fastapi.responses import Response

    vis = visible_program_ids(U(request))
    with session() as s:
        found, _also = library.search(library.index(s, vis), q, kind, program, health)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "Program",
            "Version",
            "Course",
            "Reference",
            "Title",
            "Type",
            "Lightcast skills",
            "Lightcast IDs",
            "Exit level",
            "Minutes",
            "Revision",
            "State",
            "Health",
            "Accessibility",
            "Rights",
        ]
    )
    for r in found:
        w.writerow(
            [
                r["program"],
                r["version"],
                r["course"],
                r["ref"],
                r["title"],
                r["kind"],
                "; ".join(r["skills"]),
                "; ".join(r["lightcast_ids"]),
                "; ".join(r["levels"]),
                r["minutes"] or "",
                r["revision"],
                r["state"],
                r["health"],
                r["accessibility"],
                r["rights"],
            ]
        )
    return Response(buf.getvalue().encode(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="library.csv"'})


@router.get("/governance", response_class=HTMLResponse)
def gov_page(request: Request):
    with session() as s:
        vis = visible_program_ids(U(request))
        progs = [p for p in s.execute(select(Program)).scalars() if vis is None or p.id in vis]
        packs = []
        for d in methodology.all_latest(s):
            n = sum(1 for p in progs if methodology.definition(s, p)["key"] == d["key"])
            packs.append(
                {
                    "profile": d["name"],
                    "pack": f"{d['prompt_pack']['key']} v{d['prompt_pack']['version']}",
                    "prompts": d["prompt_pack"]["prompts"],
                    "programs": n,
                    "methods": ", ".join(d.get("methods", [])),
                }
            )
    return page(
        request,
        "governance.html",
        section="governance",
        packs=packs,
        models=governance.models(),
        prompts=governance.prompts(),
        eval_sets=governance.eval_sets(),
        eval_runs=governance.eval_runs(),
        incidents=governance.incidents(),
        changes=list(reversed(governance.changes()))[:60],
        subs=governance.SUBPROCESSORS,
        handling=governance.DATA_HANDLING,
        facts=governance.AI_FACTS,
        never=governance.NEVER,
        progs=progs,
    )


@router.post("/governance/incident")
def gov_incident(request: Request, title: str = Form(...), detail: str = Form(""), severity: str = Form("moderate"), program: str = Form(""), asset: str = Form("")):
    if not (can(request, "incident.manage") or can(request, "event.raise")):
        return back("/governance", err="Your role cannot report incidents.")
    iid = governance.report_incident(title, detail, severity, program, asset, who(request))
    return back("/governance", msg=f"Incident {iid} reported. The AI Governance Lead triages it.")


@router.post("/governance/incident/resolve")
def gov_resolve(request: Request, iid: str = Form(...), resolution: str = Form("")):
    if r := deny(request, "incident.manage", "/governance"):
        return r
    err = governance.resolve_incident(iid, resolution, who(request))
    return back("/governance", msg="" if err else f"{iid} resolved", err=err)


@router.post("/governance/prompt")
def gov_prompt(request: Request, prompt_id: str = Form(...), owner: str = Form(""), notes: str = Form("")):
    if r := deny(request, "governance.edit", "/governance"):
        return r
    governance.save_prompt_note(prompt_id, owner, notes, who(request))
    return back("/governance", msg=f"Prompt {prompt_id} updated in the register.")


@router.get("/admin", response_class=HTMLResponse)
def admin(request: Request):
    if not can(request, "users.manage"):
        return back("/", err="Only the Administrator manages users and roles.")
    with session() as s:
        workers = list(s.execute(select(WorkerBeat).order_by(WorkerBeat.pool, WorkerBeat.name)).scalars())
        q = dict(s.execute(select(Job.status, func.count()).group_by(Job.status)).all())
        failed = list(s.execute(select(Job).where(Job.status == "failed").order_by(Job.id.desc()).limit(20)).scalars())
    fresh = lambda w: (now() - w.last_seen).total_seconds() < 90
    return page(request, "admin.html", section="admin", users=auth.all_users(), workers=workers, q=q, fresh=fresh, failed=failed, perms=list(rbac.PERMS.keys()))


@router.post("/admin/users")
def admin_create(
    request: Request,
    username: str = Form(...),
    name: str = Form(...),
    email: str = Form(""),
    role_: str = Form(..., alias="role"),
    password: str = Form(...),
    expertise: str = Form(""),
):
    if r := deny(request, "users.manage", "/admin"):
        return r
    if role_ not in rbac.ROLES:
        return back("/admin", err="Pick a role from the list.")
    if len(password) < auth.MIN_PASSWORD:
        return back("/admin", err=f"Temporary passwords need at least {auth.MIN_PASSWORD} characters.")
    uid, err = auth.create_user(username, name, email, role_, password, expertise, must_change=True)
    if err:
        return back("/admin", err=err)
    return back("/admin", msg=f"Account {username} created as {role_}. They set their own password at first sign-in.")


@router.post("/admin/users/{uid}")
def admin_update(request: Request, uid: int, role_: str = Form("", alias="role"), active: str = Form(""), reset: str = Form(""), expertise: str = Form(None)):
    if r := deny(request, "users.manage", "/admin"):
        return r
    with session() as s:
        u = s.get(User, uid)
        if not u:
            return back("/admin", err="User not found.")
        if u.id == U(request).id and (active == "no" or (role_ and role_ != rbac.ADMIN)):
            return back("/admin", err="You cannot deactivate or demote your own account.")
        changed = False
        if role_ in rbac.ROLES and role_ != u.role:
            u.role, changed = role_, True
        if active in ("yes", "no") and (active == "yes") != bool(u.active):
            u.active, changed = active == "yes", True
        if expertise is not None:
            u.expertise = expertise
        msg = f"{u.username} updated."
        if reset:
            if len(reset) < auth.MIN_PASSWORD:
                return back("/admin", err=f"Temporary passwords need at least {auth.MIN_PASSWORD} characters.")
            u.password_hash, u.must_change, changed = auth.hash_pw(reset), True, True
            msg += " Temporary password set; they must change it at sign-in."
        if changed:
            auth.bump_session(s, u)  # role, status or password changed: end their current sessions
        log(s, 0, who(request), "access", f"Account {u.username} updated by {who(request)}: role {u.role}, {'active' if u.active else 'deactivated'}.")
    return back("/admin", msg=msg)


@router.post("/jobs/retry")
def jobs_retry(request: Request, program: int | None = Form(None)):
    if r := deny(request, "jobs.retry", f"/p/{program}/audit" if program else "/admin"):
        return r
    n = retry_failed(program)
    if program:
        advance(program)
    return back(f"/p/{program}/audit" if program else "/admin", msg=f"Requeued {n} failed job(s)")
