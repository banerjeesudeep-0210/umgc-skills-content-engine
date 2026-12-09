"""Improvement: tickets, Lightcast refresh, recurring reports, maintenance releases."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from ... import maintenance
from ...db import Job, get_record, list_records, log, session
from ...orchestrator import advance, decide_ticket
from ...queue import enqueue
from ...stages import improve
from ..core import back, can, deny, ppage, role, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/improve", response_class=HTMLResponse)
def improve_page(request: Request, pid: int):
    tab = tab_of(request, "improve")
    with session() as s:
        tickets = [r.data for r in list_records(s, pid, "ticket")]
        sm = get_record(s, pid, "skills_map")
        assets = sorted(r.key for r in list_records(s, pid, "asset"))
        rels = sorted([(r.key, r.status, r.data) for r in list_records(s, pid, "release")], key=lambda t: [int(x) for x in t[0].split(".")])
        refresh_jobs = list(s.query(Job).filter(Job.program_id == pid, Job.task == "refresh.lightcast").order_by(Job.id.desc()).limit(10))
        cyc = maintenance.cycle(s, pid) if tab == "cycle" else None
    return ppage(
        request,
        pid,
        "improve",
        "improve.html",
        tab=tab,
        tickets=tickets,
        decided=decision_log(tickets),
        refresh=(sm.data.get("last_refresh") if sm else None),
        assets=assets,
        rels=rels,
        refresh_jobs=refresh_jobs,
        cyc=cyc,
    )


def decision_log(tickets: list[dict]) -> list[dict]:
    """Decided tickets grouped by release, signal and outcome, newest release first, so a long cohort scan reads as a few decisions."""
    groups: dict = {}
    for t in tickets:
        if t.get("status") == "proposed":
            continue
        dec = t.get("decision") or {}
        key = (t.get("release") or "", t["signal"], t["status"], dec.get("note", ""))
        g = groups.setdefault(key, {"release": key[0], "signal": key[1], "status": key[2], "note": key[3], "tickets": [], "targets": set(), "by": set(), "at": ""})
        g["tickets"].append(t)
        if t.get("target_asset"):
            g["targets"].add(t["target_asset"])
        if dec.get("by"):
            g["by"].add(f"{dec['by']} ({dec.get('role', '')})" if dec.get("role") else dec["by"])
        g["at"] = max(g["at"], dec.get("at", "") or "")
    out = list(groups.values())
    for g in out:
        g["targets"] = sorted(g["targets"])
        g["by"] = sorted(g["by"])
    out.sort(key=lambda g: ([int(x) for x in g["release"].split(".") if x.isdigit()], len(g["tickets"])), reverse=True)
    return out


@router.post("/p/{pid}/ticket")
def ticket_decide(request: Request, pid: int, ticket_id: str = Form(...), decision: str = Form(...), change_class: str = Form("routine"), note: str = Form("")):
    url = f"/p/{pid}/improve?tab=tickets"
    if not (can(request, "ticket.routine") or can(request, "ticket.material")):
        return back(url, err="Your role cannot decide change tickets.")
    err = decide_ticket(pid, ticket_id, decision, who(request), role(request), change_class, note)
    return back(url, msg="" if err else f"Ticket {ticket_id} {decision}d", err=err)


@router.post("/p/{pid}/event")
def raise_event(request: Request, pid: int, title: str = Form(...), detail: str = Form(""), target: str = Form(""), change_class: str = Form("material")):
    url = f"/p/{pid}/improve?tab=tickets"
    if r := deny(request, "event.raise", url):
        return r
    tid = improve.raise_event(pid, title, detail, target, change_class)
    advance(pid)
    return back(url, msg=f"Ticket {tid} raised")


@router.post("/p/{pid}/refresh")
def refresh_now(request: Request, pid: int):
    url = f"/p/{pid}/improve?tab=refresh"
    if r := deny(request, "refresh.run", url):
        return r
    with session() as s:
        n = s.query(Job).filter(Job.program_id == pid, Job.task == "refresh.lightcast").count()
        enqueue(s, pid, "refresh", "refresh.lightcast", f"refresh.lightcast:manual{n + 1}", {})
        log(s, pid, who(request), "improve", "Lightcast refresh requested.")
    return back(url, msg="Lightcast refresh queued on the skills worker")
