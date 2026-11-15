"""Insights: dashboard, eight reports, demographics."""

from __future__ import annotations

import json

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from ... import quality
from ... import spec as specmod
from ...db import list_records, locked, log, put_record, session
from ..core import back, deny, ppage, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/insights", response_class=HTMLResponse)
def insights(request: Request, pid: int):
    tab = tab_of(request, "insights")
    with session() as s:
        ms = sorted([r.data for r in list_records(s, pid, "metrics")], key=lambda d: [int(x) for x in d["release"].split(".")])
        sp = specmod.get_spec(s, pid)
        demo = quality.demographics(s, pid, sp.get("attributes", [])) if tab == "demographics" else None
        previews = {k: quality.report_rows(s, pid, k) for k, _, _ in quality.REPORTS} if tab == "reports" else {}
    return ppage(request, pid, "insights", "insights.html", tab=tab, ms=ms, m=ms[-1] if ms else None, demo=demo, spec=sp, reports=quality.REPORTS, previews=previews)


@router.get("/p/{pid}/reports/{key}.csv")
def report_csv(pid: int, key: str):
    with session() as s:
        data = quality.report_csv(s, pid, key)
    return Response(data, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{key} report - Program {pid}.csv"'})


@router.post("/p/{pid}/demographics")
def demo_config(request: Request, pid: int, attributes: str = Form("")):
    url = f"/p/{pid}/insights?tab=demographics"
    if r := deny(request, "demographics.config", url):
        return r
    with locked(pid) as s:
        sp = json.loads(json.dumps(specmod.get_spec(s, pid)))
        sp["attributes"] = [a.strip() for a in attributes.split(",") if a.strip()]
        put_record(s, pid, "spec", "main", sp)
        log(s, pid, who(request), "measure", f"Learner attributes set: {', '.join(sp['attributes'])}.")
    return back(url, msg="Attributes saved.")
