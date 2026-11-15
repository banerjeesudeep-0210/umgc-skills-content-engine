"""Learner Experience: preview, AI tutor, integration."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ... import spec as specmod
from ...db import Statement, get_record, list_records, session
from ...stages import learn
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
        bp = get_record(s, pid, "blueprint")
        sp = specmod.get_spec(s, pid)
    return ppage(
        request, pid, "learner", "learner.html", tab=tab, mods=mods, cur=cur, screen=screen, lti=lti, n_st=n_st, recent=recent, asked=asked, bp=bp.data if bp else None, spec=sp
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
