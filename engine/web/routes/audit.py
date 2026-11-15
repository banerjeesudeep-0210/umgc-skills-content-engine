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


@router.get("/p/{pid}/audit", response_class=HTMLResponse)
def audit(request: Request, pid: int, kind: str = "skills_map", i: int | None = None):
    tab = tab_of(request, "audit")
    with session() as s:
        events = list(s.query(Event).filter(Event.program_id == pid).order_by(Event.id.desc()).limit(400)) if tab == "activity" else []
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
    )
