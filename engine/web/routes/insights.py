"""Insights: dashboard, eight reports, demographics."""

from __future__ import annotations

import json

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select

from ... import analytics, quality
from ... import spec as specmod
from ...db import Statement, get_record, list_records, locked, log, put_record, session
from .. import charts
from ..core import back, deny, ppage, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/insights", response_class=HTMLResponse)
def insights(request: Request, pid: int):
    tab = tab_of(request, "insights")
    q = request.query_params
    ctx = {}
    with session() as s:
        ms = sorted([r.data for r in list_records(s, pid, "metrics")], key=lambda d: [int(x) for x in d["release"].split(".")])
        sp = specmod.get_spec(s, pid)
        demo = quality.demographics(s, pid, sp.get("attributes", [])) if tab in ("demographics", "dashboard") and ms else None
        previews = {}
        if tab == "reports":
            st = list(s.execute(select(Statement).where(Statement.program_id == pid)).scalars())
            previews = {k: quality.report_rows(s, pid, k, st) for k, _, _ in quality.REPORTS}
        an = analytics.get(s, pid, ms[-1]["release"]) if ms else None
        bp = get_record(s, pid, "blueprint")
        courses = bp.data["courses"] if bp else []
        if an:
            target = an["summary"]["target"] or 70
            ctx["chart_weeks"] = charts.weekly(an["weeks"], an["learners"], target, an.get("spike_week"))
            if tab == "course":
                cid = q.get("course") or (an["weeks"][an["spike_week"] - 1]["course_id"] if an.get("spike_week") else courses[0]["course_id"])
                ctx["course"] = an["by_course"].get(cid)
                ctx["course_id"] = cid
            if tab == "path":
                sel = q.get("node") or (an["flagged"][0]["id"] if an["flagged"] else None)
                ctx["sel"] = next((x for x in an["nodes"] if x["id"] == sel), None)
                ctx["chart_path"] = charts.path_map(an["nodes"], courses, an["active_by_week"], sel, f"/p/{pid}/insights?tab=path&node=")
            if tab == "learners":
                lid = q.get("learner")
                if lid and any(r["learner"] == lid for r in an["roster"]):
                    g = analytics.learner_graph(s, pid, lid)
                    w = g.get("weakest")
                    note = ""
                    if w:
                        wn = next((n["name"] for c in g["competencies"] for n in c["skills"] if n["skill_id"] == w), w)
                        flagged_mods = [x["id"] for x in an["flagged"] if x["health"] == "issue" and w in x.get("skills", [])]
                        note = f"Weakest prerequisite: {wn}" + (f". Module {', '.join(flagged_mods)} teaching it is flagged as a likely content issue." if flagged_mods else ".")
                    ctx["graph"] = g
                    ctx["chart_graph"] = charts.knowledge_graph(g, note)
                    ctx["chart_scores"] = charts.scores(
                        [x["score"] for x in g["weekly"]], [w["avg_score"] for w in an["weeks"]], f"{lid} knowledge check scores by week against the cohort average."
                    )
                    ctx["learner"] = next(r for r in an["roster"] if r["learner"] == lid)
                st_f = q.get("status", "")
                ctx["status"] = st_f
                ctx["roster"] = [r for r in an["roster"] if not st_f or r["status"] == st_f]
    return ppage(
        request,
        pid,
        "insights",
        "insights.html",
        tab=tab,
        ms=ms,
        m=ms[-1] if ms else None,
        demo=demo,
        spec=sp,
        reports=quality.REPORTS,
        previews=previews,
        an=an,
        courses=courses,
        **ctx,
    )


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
