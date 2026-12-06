"""Learner Experience: preview, AI tutor, integration."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ... import analytics
from ... import spec as specmod
from ...db import Statement, get_record, list_records, session
from ...stages import learn
from .. import charts
from ..core import ppage, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/learner", response_class=HTMLResponse)
def learner(request: Request, pid: int, module: str = "", screen: int = 0):
    tab = tab_of(request, "learner")
    with session() as s:
        mods = [(r.data["ref_id"], r.data["title"], r.key) for r in list_records(s, pid, "asset") if r.data["asset_type"] == "module" and r.data.get("state") == "validated"]
        cur = None
        if mods:
            k = next((m[2] for m in mods if m[0] == module), mods[0][2])
            a = get_record(s, pid, "asset", k).data
            cur = {"ref": a["ref_id"], "title": a["title"], "content": a["revisions"][str(a["revision"])], "key": k}
        rels = sorted([r for r in list_records(s, pid, "release")], key=lambda r: [int(x) for x in r.key.split(".")])
        lti = rels[-1].data.get("lti_tool_config") if rels else None
        n_st = s.query(Statement).filter(Statement.program_id == pid).count()
        recent = list(s.query(Statement).filter(Statement.program_id == pid).order_by(Statement.id.desc()).limit(25))
        asked = list(s.query(Statement).filter(Statement.program_id == pid, Statement.verb == "asked").order_by(Statement.id.desc()).limit(10))
        prog = None
        if tab == "progress":
            an = analytics.get(s, pid)
            if an and an["roster"]:
                lid = request.query_params.get("as") or next(
                    (r["learner"] for r in an["roster"] if r["status"] != "Completed" and r["avg_score"] is not None), an["roster"][0]["learner"]
                )
                g = analytics.learner_graph(s, pid, lid)
                r = next((x for x in an["roster"] if x["learner"] == lid), an["roster"][0])
                sp_ = specmod.get_spec(s, pid)
                w = g.get("weakest")
                wname = next((n["name"] for c in g["competencies"] for n in c["skills"] if n["skill_id"] == w), None)
                teach = next((m for c in (get_record(s, pid, "blueprint").data["courses"]) for m in c["modules"] if w in m.get("skill_ids", [])), None)
                prog = {
                    "learner": lid,
                    "row": r,
                    "graph": g,
                    "spec": sp_,
                    "weakest_name": wname,
                    "teach": teach,
                    "chart_graph": charts.knowledge_graph(g, f"Start here: {wname} unlocks the skills after it" if wname else ""),
                    "chart_scores": charts.scores(
                        [x["score"] for x in g["weekly"]], [w_["avg_score"] for w_ in an["weeks"]], "Your knowledge check scores by week against the class average."
                    ),
                    "learners": [x["learner"] for x in an["roster"][:40]],
                }
        bp = get_record(s, pid, "blueprint")
        sp = specmod.get_spec(s, pid)
    return ppage(
        request,
        pid,
        "learner",
        "learner.html",
        tab=tab,
        mods=mods,
        cur=cur,
        screen=screen,
        lti=lti,
        n_st=n_st,
        recent=recent,
        asked=asked,
        bp=bp.data if bp else None,
        spec=sp,
        prog=prog,
    )


@router.post("/p/{pid}/tutor")
async def tutor(request: Request, pid: int):
    body = await request.json()
    out = learn.tutor_answer(pid, body.get("q", ""), body.get("mode", "socratic"), body.get("module") or None)
    with session() as s:
        s.add(
            Statement(
                program_id=pid,
                learner="preview:" + (who(request) or "user")[:30],
                verb="asked",
                object_id=f"M-{(out['sources'] or [{}])[0].get('module', 'NA')}",
                extra={"topic": body.get("q", "")[:80], "category": out["category"]},
            )
        )
    return JSONResponse(out)
