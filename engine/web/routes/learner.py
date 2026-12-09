"""Learner Experience: preview, AI tutor, integration."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ... import analytics
from ... import spec as specmod
from ...db import Statement, get_record, list_records, session
from ...stages import learn
from .. import charts
from ..core import T, ppage, tab_of, who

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
        asked, seen = [], set()
        for st in s.query(Statement).filter(Statement.program_id == pid, Statement.verb == "asked").order_by(Statement.id.desc()).limit(400):
            if st.learner in seen:
                continue  # the latest question from each learner, so one learner does not fill the list
            seen.add(st.learner)
            asked.append(st)
            if len(asked) >= 10:
                break
        prog = progress_data(s, pid, request.query_params.get("as")) if tab == "progress" else None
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


def progress_data(s, pid, lid=None):
    """One learner's progress page: completion, scores against the class, skill states and the next best step."""
    an = analytics.get(s, pid)
    if not an or not an["roster"]:
        return None
    lid = (
        lid
        if lid and any(r["learner"] == lid for r in an["roster"])
        else next((r["learner"] for r in an["roster"] if r["status"] != "Completed" and r["avg_score"] is not None), an["roster"][0]["learner"])
    )
    g = analytics.learner_graph(s, pid, lid)
    r = next((x for x in an["roster"] if x["learner"] == lid), an["roster"][0])
    sp_ = specmod.get_spec(s, pid)
    w = g.get("weakest")
    wname = next((n["name"] for c in g["competencies"] for n in c["skills"] if n["skill_id"] == w), None)
    teach = next((m for c in (get_record(s, pid, "blueprint").data["courses"]) for m in c["modules"] if w in m.get("skill_ids", [])), None)
    return {
        "learner": lid,
        "row": r,
        "graph": g,
        "spec": sp_,
        "weakest_name": wname,
        "teach": teach,
        "chart_graph": charts.knowledge_graph(g, f"Start here: {wname} unlocks the skills after it" if wname else ""),
        "chart_scores": charts.scores([x["score"] for x in g["weekly"]], [w_["avg_score"] for w_ in an["weeks"]], "Your knowledge check scores by week against the class average."),
        "learners": [x["learner"] for x in an["roster"][:40]],
    }


# ------------------------------------------------------------------ learner mode: the full-screen learner view
def _learner_ctx(s, pid, lid):
    """Everything the learner view needs: the course week by week, what this learner has finished, and where to resume."""
    from ...db import Program

    p = s.get(Program, pid)
    bp_rec = get_record(s, pid, "blueprint")
    sp = specmod.get_spec(s, pid)
    released = {}
    for r in list_records(s, pid, "asset"):
        if r.data["asset_type"] == "module" and r.data.get("state") == "validated":
            released[r.data["ref_id"]] = r
    an = analytics.get(s, pid)
    roster = an["roster"] if an else []
    if not (lid and any(x["learner"] == lid for x in roster)):
        # default to a learner in the middle of the course, so the preview shows a real place to resume
        mid = sorted((x for x in roster if x["avg_score"] is not None and 0 < x["progress"] < 100), key=lambda x: (x["avg_score"] < 70, abs(x["progress"] - 45)))
        lid = mid[0]["learner"] if mid else (roster[0]["learner"] if roster else None)
    row = next((x for x in roster if x["learner"] == lid), None)
    g = analytics.learner_graph(s, pid, lid) if lid else None
    courses = bp_rec.data["courses"] if bp_rec else []
    order = [m["module_id"] for c in courses for m in c["modules"]]
    n_done = min(g["completed"], len(order)) if g else 0
    done = set(order[:n_done])
    cur_id = next((m for m in order if m not in done and m in released), None) or (order[n_done - 1] if n_done else (order[0] if order else None))
    weeks = []
    for i, c in enumerate(courses):
        mods = []
        for m in c["modules"]:
            st = "done" if m["module_id"] in done else ("cur" if m["module_id"] == cur_id else ("todo" if m["module_id"] in released else "locked"))
            mods.append({**m, "status": st})
        nd = sum(1 for m in mods if m["status"] == "done")
        cst = "done" if nd == len(mods) and mods else ("cur" if any(m["status"] == "cur" for m in mods) else "next")
        weeks.append({"n": i + 1, "id": c["course_id"], "name": c["name"].split(": ", 1)[-1], "hours": c.get("learner_hours"), "mods": mods, "done": nd, "status": cst})
    cur_week = next((w for w in weeks if w["status"] == "cur"), weeks[-1] if weeks else None)
    cur_mod = next((m for w in weeks for m in w["mods"] if m["module_id"] == cur_id), None)
    comps = []
    if g:
        for c in g["competencies"]:
            tot = len(c["skills"]) or 1
            mast = sum(1 for k in c["skills"] if k["state"] == "mastered")
            dev = sum(1 for k in c["skills"] if k["state"] == "developing")
            started = any(k["state"] != "not started" for k in c["skills"])
            comps.append(
                {
                    "name": c["name"],
                    "pct": round(100 * mast / tot),
                    "mastered": mast,
                    "developing": dev,
                    "total": len(c["skills"]),
                    "started": started,
                    "week": min((k["week"] for k in c["skills"]), default=None),
                }
            )
    up_next = []
    if cur_mod:
        seen = False
        for w in weeks:
            for m in w["mods"]:
                if seen and len(up_next) < 3:
                    up_next.append({**m, "week": w["n"]})
                if m["module_id"] == cur_id:
                    seen = True
    return {
        "p": p,
        "spec": sp,
        "weeks": weeks,
        "cur_week": cur_week,
        "cur_mod": cur_mod,
        "released": released,
        "learner": lid,
        "row": row,
        "graph": g,
        "roster": sorted({x["learner"] for x in roster[:40]} | ({lid} if lid else set())),
        "comps": comps,
        "up_next": up_next,
        "n_modules": len(order),
        "n_done": n_done,
        "first_name": {"L": "Jordan"}.get((lid or "L")[0], "there"),
    }


def _learn_page(request, pid, tpl, **kw):
    with session() as s:
        d = _learner_ctx(s, pid, request.query_params.get("as"))
        d.update({k: v(s, d) if callable(v) else v for k, v in kw.items()})
    if d["p"] is None:
        return HTMLResponse("Program not found", status_code=404)
    d["request"] = request
    d["as_q"] = f"?as={d['learner']}" if d["learner"] else ""
    return T.TemplateResponse(request, tpl, d)


@router.get("/p/{pid}/learn", response_class=HTMLResponse)
def learn_home(request: Request, pid: int):
    return _learn_page(request, pid, "learn/home.html", view="home")


@router.get("/p/{pid}/learn/progress", response_class=HTMLResponse)
def learn_progress(request: Request, pid: int):
    return _learn_page(request, pid, "learn/progress.html", view="progress", prog=lambda s, d: progress_data(s, pid, d["learner"]))


@router.get("/p/{pid}/learn/m/{module}", response_class=HTMLResponse)
def learn_module(request: Request, pid: int, module: str, screen: int = 0):
    def content(s, d):
        rec = d["released"].get(module)
        if rec is None:
            return None
        a = rec.data
        return a["revisions"][str(a["revision"])]

    def where(s, d):
        for w in d["weeks"]:
            for m in w["mods"]:
                if m["module_id"] == module:
                    return {"week": w, "mod": m}
        return None

    return _learn_page(request, pid, "learn/lesson.html", view="lesson", module_id=module, screen=max(0, screen), content=content, at=where)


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
