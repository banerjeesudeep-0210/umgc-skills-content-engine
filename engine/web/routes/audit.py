"""Audit: activity, version history, API calls."""

from __future__ import annotations

import difflib
import json
from collections import Counter

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ... import edits
from ...db import ApiCall, Event, Job, session
from ..core import ppage, tab_of

router = APIRouter()

DECISION_STAGES = ("client", "validation", "magic")


def _kind(e) -> str:
    """People, workers or decisions: how the activity timeline groups an event."""
    if e.stage in DECISION_STAGES:
        return "decisions"
    if e.actor == "orchestrator" or e.actor.startswith("worker:"):
        return "workers"
    return "people"


@router.get("/p/{pid}/audit", response_class=HTMLResponse)
def audit(request: Request, pid: int, kind: str = "skills_map", i: int | None = None, who: str = ""):
    tab = tab_of(request, "audit")
    totals = {}
    with session() as s:
        if tab == "activity":
            from sqlalchemy import func

            rows = s.query(Event.actor, Event.stage, func.count()).filter(Event.program_id == pid).group_by(Event.actor, Event.stage).all()
            for actor, stage, n in rows:
                k = _kind(type("E", (), {"actor": actor or "", "stage": stage or ""})())
                totals[k] = totals.get(k, 0) + n
            totals["all"] = sum(totals.values())
        events = list(s.query(Event).filter(Event.program_id == pid).order_by(Event.id.desc()).limit(1500)) if tab == "activity" else []
        if who in ("people", "workers", "decisions"):
            events = [e for e in events if _kind(e) == who]
        events = events[:300]
        calls = list(s.query(ApiCall).filter(ApiCall.program_id == pid).order_by(ApiCall.id.desc()).limit(300)) if tab == "api" else []
        by = Counter((c.service, c.mode, c.path.split("?")[0]) for c in s.query(ApiCall).filter(ApiCall.program_id == pid)) if tab == "api" else {}
        hist = edits.history(s, pid, kind) if tab == "history" else []
        jobs = list(s.query(Job).filter(Job.program_id == pid).order_by(Job.id.desc()).limit(60)) if tab == "activity" else []
    d_html = None
    if tab == "history" and i is not None and 0 <= i < len(hist):
        cur = hist[i]["data"]
        prev = hist[i + 1]["data"] if i + 1 < len(hist) else {}
        dump = lambda d: json.dumps({k: v for k, v in d.items() if k in ("skills", "competencies", "courses", "objectives", "assessments")}, indent=1, sort_keys=True).splitlines()
        d_html = difflib.HtmlDiff(wrapcolumn=90).make_table(dump(prev), dump(cur), "previous", f"{hist[i]['by']} {hist[i]['at']}", context=True, numlines=1)
    return ppage(
        request,
        pid,
        "audit",
        "audit.html",
        tab=tab,
        events=events,
        calls=calls,
        by=sorted(by.items(), key=lambda t: -t[1]) if by else [],
        hist=hist,
        kind=kind,
        i=i,
        d_html=d_html,
        jobs=jobs,
        totals=totals,
        who=who,
        kind_of=_kind,
    )


@router.get("/p/{pid}/audit.csv")
def audit_csv(request: Request, pid: int):
    """The full activity log as a spreadsheet."""
    import csv
    import io

    from fastapi.responses import Response

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["When (UTC)", "Who", "Kind", "Stage", "What"])
    with session() as s:
        for e in s.query(Event).filter(Event.program_id == pid).order_by(Event.id.desc()):
            w.writerow([e.at.strftime("%Y-%m-%d %H:%M:%S"), e.actor, _kind(e), e.stage, e.message])
    return Response(buf.getvalue().encode(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="audit-{pid}.csv"'})
