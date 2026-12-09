"""Development Studio: outline, weekly map, assets, collaborative editor, comments, review gates."""

from __future__ import annotations

import difflib

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from ... import collab, content_html, docsgen, edits, quality, sources, studio
from ... import outline as outlinemod
from ... import spec as specmod
from ...db import Gate, Program, get_record, list_records, locked, log, now, put_record, session
from ...orchestrator import advance, bulk_approve
from ...stages.qa import asset_text
from ..core import back, can, claim, deny, grid_spec, jdeny, ppage, role, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/develop", response_class=HTMLResponse)
def develop(request: Request, pid: int, gate: int | None = None, state: str = "", course: str = "", sort: str = ""):
    tab = tab_of(request, "develop")
    if tab in ("outline", "weekly"):
        advance(pid)  # idempotent: makes sure an approved Blueprint has its outline queued
    with session() as s:
        assets = [r.data for r in list_records(s, pid, "asset")]
        vg = list(s.query(Gate).filter(Gate.program_id == pid, Gate.kind == "validation", Gate.status == "pending").order_by(Gate.id))
        ug = list(
            s.query(Gate).filter(Gate.program_id == pid, Gate.kind != "validation", Gate.gate_key.in_(["client.blueprint", "client.prototype", "client.sprint1", "client.sprint2", "client.qa"])).order_by(Gate.id)
        )
        comments = [r.data for r in list_records(s, pid, "comment")]
        bp = get_record(s, pid, "blueprint")
        courses = [(c["course_id"], c["name"]) for c in bp.data["courses"]] if bp else []
        tm = studio.team(s, pid)
        olr = get_record(s, pid, "outline")
        ol_lock = edits.lock_state(s, pid, "outline")
        ol_gate = s.query(Gate).filter(Gate.program_id == pid, Gate.gate_key == "magic.outline").first()
        grid = None
        if olr and tab == "outline":
            grid = grid_spec(request, s, pid, "outline", olr, outlinemod.COLUMNS, olr.data["rows"], "outline.edit", ol_lock["locked"])
        weeks = outlinemod.weekly_map(s, pid) if tab == "weekly" else None
        exitcov = outlinemod.exit_coverage(s, pid, olr.data["rows"]) if (olr and tab == "outline") else None
        has_bp = bool(bp)
        sp = specmod.get_spec(s, pid)
    claim(request, grid)
    all_assets = assets
    if state:
        assets = [a for a in assets if a.get("state") == state]
    if course:
        assets = [a for a in assets if a["course_id"] == course]
    if sort == "rev":
        assets = sorted(assets, key=lambda a: -int(a.get("revision") or 1))
    guide = docsgen.build(pid, "guides") if tab == "guides" else None
    return ppage(
        request,
        pid,
        "develop",
        "develop.html",
        tab=tab,
        assets=assets,
        all_assets=all_assets,
        exitcov=exitcov,
        vg=vg,
        ug=ug,
        gate=gate,
        comments=comments,
        courses=courses,
        state=state,
        sort=sort,
        course=course,
        team=tm,
        guide=guide,
        outline=olr.data if olr else None,
        ol_lock=ol_lock,
        ol_gate=ol_gate,
        grid=grid,
        weeks=weeks,
        has_bp=has_bp,
        spec=sp,
    )


@router.post("/p/{pid}/bulk")
def gate_bulk(request: Request, pid: int, gate_no: int = Form(...), note: str = Form("")):
    url = f"/p/{pid}/develop?tab=reviews&gate={gate_no}"
    if r := deny(request, f"gate.val{gate_no}", url):
        return r
    res = bulk_approve(pid, gate_no, who(request), note, role=role(request))
    msg = f"Gate {gate_no}: {res['approved']} approved"
    if res["skipped"]:
        msg += f"; {len(res['skipped'])} blocked by findings and need an individual decision"
    return back(url, msg=msg)


@router.get("/p/{pid}/asset/{key}", response_class=HTMLResponse)
def asset_page(request: Request, pid: int, key: str, rev: int | None = None, diff: int | None = None):
    with session() as s:
        r = get_record(s, pid, "asset", key)
        if not r:
            return back(f"/p/{pid}/develop", err="Asset not found")
        a = r.data
        sm = get_record(s, pid, "skills_map").data
        gates = list(s.query(Gate).filter(Gate.program_id == pid, Gate.gate_key.like(f"val:{key}:%")).order_by(Gate.id))
        a11y = quality.a11y_records(s, pid).get(key)
        reuse = get_record(s, pid, "reuse", key)
        reuse = reuse.data if reuse else None
    rev = rev or a["revision"]
    content = a["revisions"].get(str(rev)) or {}
    item_tags = []
    if content.get("items"):
        sk = {k["skill_id"]: k for k in sm["skills"]}
        conf = a.get("item_skills", {})
        for it in content["items"]:
            k = sk.get(it.get("skill_id"), {})
            text = (it.get("stem", "") + " " + " ".join(o.get("text", "") for o in it.get("options", []))).lower()
            names = {(k.get("lightcast_skill_name") or "").lower(), (k.get("name") or "").lower()} | {x.get("surface_form", "").lower() for x in k.get("source_spans", [])}
            found = sorted(n for n in names if n and n in text)
            item_tags.append({"item_id": it["item_id"], "skill_id": it.get("skill_id"), "found": found, "confirmed": conf.get(it["item_id"])})
    d_html = None
    if diff and str(diff) in a["revisions"] and str(rev) in a["revisions"]:
        old, new = asset_text(a["revisions"][str(diff)]).splitlines(), asset_text(a["revisions"][str(rev)]).splitlines()
        d_html = difflib.HtmlDiff(wrapcolumn=80).make_table(old, new, f"r{diff}", f"r{rev}", context=True, numlines=1)
    return ppage(
        request,
        pid,
        "develop",
        "asset.html",
        tab="board",
        a=a,
        rev=rev,
        content=a["revisions"].get(str(rev)),
        item_tags=item_tags,
        reuse=reuse,
        checks=a["checks"].get(str(rev)),
        prov=a["provenance"].get(str(rev)),
        gates=gates,
        skills={k["skill_id"]: k for k in sm["skills"]},
        diff=diff,
        d_html=d_html,
        a11y=a11y,
        html=_content_html(a, a["revisions"].get(str(rev)) or {}),
    )


@router.post("/p/{pid}/asset/{key}/item-skill")
def item_skill(request: Request, pid: int, key: str, item_id: str = Form(...), skill_id: str = Form(...)):
    """A person confirms or changes the skill an assessment item measures. The tag is metadata: the change is logged,
    the trace and coverage use it from now on, and the item text is untouched."""
    url = f"/p/{pid}/asset/{key}#tags"
    if r := deny(request, "content.edit", url):
        return r
    with locked(pid) as s:
        r = get_record(s, pid, "asset", key)
        sm = get_record(s, pid, "skills_map").data
        if not r or skill_id not in {k["skill_id"] for k in sm["skills"]}:
            return back(url, err="Pick a skill from this Program's skills map.")
        a = dict(r.data)
        c = dict(a["revisions"][str(a["revision"])])
        items = [dict(i) for i in c.get("items", [])]
        old = next((i.get("skill_id") for i in items if i["item_id"] == item_id), None)
        for i in items:
            if i["item_id"] == item_id:
                i["skill_id"] = skill_id
        c["items"] = items
        a["revisions"] = dict(a["revisions"], **{str(a["revision"]): c})
        a["item_skills"] = dict(a.get("item_skills", {}), **{item_id: {"skill_id": skill_id, "by": who(request), "role": role(request), "at": now().isoformat(timespec="seconds")}})
        put_record(s, pid, "asset", key, a)
        log(s, pid, who(request), "build", f"{key} {item_id}: skill {'confirmed as' if old == skill_id else f'changed from {old} to'} {skill_id}.")
    return back(url, msg=f"{item_id} measures {skill_id}, confirmed by {who(request)}.")


def _kind(a, c):
    if a["asset_type"] == "module":
        return "module"
    if c.get("items") is not None or a.get("type") in ("knowledge check", "practice exam"):
        return "items"
    return "perf"


def _content_html(a, c):
    k = _kind(a, c)
    return content_html.module_to_html(c) if k == "module" else (content_html.perf_to_html(c) if k == "perf" else "")


@router.get("/p/{pid}/edit/{key}", response_class=HTMLResponse)
def editor(request: Request, pid: int, key: str):
    with session() as s:
        r = get_record(s, pid, "asset", key)
        if not r:
            return back(f"/p/{pid}/develop", err="Asset not found")
        a = r.data
        comments = [x.data for x in list_records(s, pid, "comment") if x.data["asset"] == key]
        sm = get_record(s, pid, "skills_map")
        tm = studio.team(s, pid)
        pack = sources.source_pack(s, pid)
        p = s.get(Program, pid)
    dr = a.get("draft") or {}
    base_rev = dr.get("base_revision", a["revision"])
    working = dr.get("content") or a["revisions"].get(str(a["revision"])) or {}
    kind = _kind(a, working)
    busy = a.get("state") in ("queued", "drafted")
    editable = can(request, "content.edit") and not busy
    room = f"p{pid}/asset/{key}/r{a['revision']}-{a.get('draft_gen', 0)}"
    seed_ok = collab.claim_seed(room, who(request)) if editable else False
    ch = a["checks"].get(str(a["revision"]), {})
    doc = {
        "room": room,
        "kind": kind,
        "editable": editable,
        "canSeed": seed_ok,
        "user": {"name": who(request), "role": role(request)},
        "seedHtml": content_html.module_to_html(working) if kind == "module" else (content_html.perf_to_html(working) if kind == "perf" else ""),
        "save": f"/p/{pid}/edit/{key}/autosave",
        "base": base_rev,
    }
    if kind == "items":
        sk = [k["skill_id"] for k in (sm.data["skills"] if sm else [])]
        cols = (
            [
                {"key": "item_id", "label": "Item", "width": 90, "readonly": True},
                {"key": "skill_id", "label": "Skill", "type": "select", "options": [""] + sk, "width": 80},
                {"key": "objective_id", "label": "Objective", "width": 80},
                {"key": "stem", "label": "Question stem", "type": "textarea", "width": 300},
            ]
            + [{"key": x, "label": f"Option {x}", "type": "textarea", "width": 180} for x in "ABCD"]
            + [
                {"key": "key", "label": "Key", "type": "select", "options": list("ABCD"), "width": 60},
                {"key": "rationale", "label": "Rationales (A: ... || B: ...)", "type": "textarea", "width": 260},
            ]
        )
        doc.update({"columns": cols, "rows": content_html.items_to_rows(working)})
    return ppage(
        request,
        pid,
        "develop",
        "editor.html",
        tab="board",
        a=a,
        c=working,
        kind=kind,
        doc=doc,
        comments=comments,
        findings=ch.get("findings", []),
        skills={k["skill_id"]: k for k in (sm.data["skills"] if sm else [])},
        team=tm,
        pack_ids=[x["id"] for x in pack],
        live=bool(p.release_version),
        busy=busy,
        editable=editable,
        draft=dr,
        screens=[sc.get("heading", "") for sc in working.get("screens", [])],
    )


@router.post("/p/{pid}/edit/{key}/autosave")
async def editor_autosave(request: Request, pid: int, key: str):
    if r := jdeny(request, "content.edit"):
        return r
    b = await request.json()
    with session() as s:
        a = get_record(s, pid, "asset", key).data
    if a.get("state") in ("queued", "drafted"):
        return JSONResponse({"error": "A worker is drafting or checking this asset; edits resume when it finishes."}, status_code=409)
    dr = a.get("draft") or {}
    base = dr.get("base_revision", a["revision"])
    cur = dr.get("content") or a["revisions"].get(str(a["revision"])) or {}
    kind = _kind(a, cur)
    if kind == "module":
        content = content_html.html_to_module(b.get("html", ""), cur)
    elif kind == "perf":
        content = content_html.html_to_perf(b.get("html", ""), cur)
    else:
        content = content_html.rows_to_items(b.get("rows", []), cur, a["ref_id"])
    if b.get("title"):
        content["title"] = b["title"].strip()
    studio.save_draft(pid, key, content, who(request), role(request), base)
    return JSONResponse(
        {
            "ok": True,
            "saved_at": now().strftime("%H:%M:%S"),
            "summary": f"{len(content.get('screens', []))} screens"
            if kind == "module"
            else (f"{len(content.get('items', []))} items" if kind == "items" else f"{len(content.get('rubric', []))} rubric rows"),
        }
    )


@router.post("/p/{pid}/edit/{key}/submit")
def editor_submit(request: Request, pid: int, key: str, change_class: str = Form("routine"), change_note: str = Form("")):
    url = f"/p/{pid}/edit/{key}"
    if r := deny(request, "content.edit", url):
        return r
    res = studio.submit_draft(pid, key, who(request), role(request), change_class, change_note)
    if res.startswith("ticket:"):
        return back(f"/p/{pid}/improve?tab=tickets", msg=f"Your revision is ticket {res[7:]}. It publishes after the decision and the five gates.")
    if res:
        return back(url, err=res)
    return back(f"/p/{pid}/asset/{key}", msg="Revision submitted. Automated checks are running; the five validation gates follow.")


@router.post("/p/{pid}/edit/{key}/discard")
def editor_discard(request: Request, pid: int, key: str):
    url = f"/p/{pid}/edit/{key}"
    if r := deny(request, "content.edit", url):
        return r
    with locked(pid) as s:
        rec = get_record(s, pid, "asset", key)
        d = dict(rec.data)
        d["draft"] = None
        d["draft_gen"] = d.get("draft_gen", 0) + 1
        rec.data = d
        log(s, pid, who(request), "author", f"Working draft of {key} discarded by {who(request)}.")
    return back(url, msg="Draft discarded. Everyone in the document now starts again from the current revision.")


@router.get("/p/{pid}/edit/{key}/history", response_class=HTMLResponse)
def editor_history(request: Request, pid: int, key: str, i: int | None = None):
    with session() as s:
        a = get_record(s, pid, "asset", key).data
    hist = (a.get("draft") or {}).get("history", [])
    base = a["revisions"].get(str((a.get("draft") or {}).get("base_revision", a["revision"])), {})
    d_html = None
    if i is not None and 0 <= i < len(hist):
        prev = hist[i - 1]["content"] if i > 0 else base
        d_html = difflib.HtmlDiff(wrapcolumn=80).make_table(
            asset_text(prev).splitlines(), asset_text(hist[i]["content"]).splitlines(), "before", f"{hist[i]['by']} {hist[i]['at']}", context=True, numlines=1
        )
    return ppage(request, pid, "develop", "draft_history.html", tab="board", a=a, hist=hist, i=i, d_html=d_html)


@router.post("/p/{pid}/assist")
async def studio_assist(request: Request, pid: int):
    if r := jdeny(request, "content.edit"):
        return r
    b = await request.json()
    return JSONResponse(sources.assist(pid, b.get("instruction", ""), b.get("heading", ""), b.get("current", ""), b.get("asset", "")))


@router.get("/p/{pid}/comments.json")
def comments_json(pid: int, asset: str):
    with session() as s:
        rows = [r.data for r in list_records(s, pid, "comment") if r.data["asset"] == asset]
    return JSONResponse(rows)


@router.post("/p/{pid}/comment")
async def add_comment(request: Request, pid: int):
    if r := jdeny(request, "comment"):
        return r
    b = await request.json()
    err = studio.add_comment(pid, b.get("asset", ""), b.get("anchor", ""), b.get("body", ""), who(request), role(request), b.get("parent", ""))
    return JSONResponse({"error": err} if err else {"ok": True}, status_code=400 if err else 200)


@router.post("/p/{pid}/comment/resolve")
async def resolve_comment(request: Request, pid: int):
    if r := jdeny(request, "comment"):
        return r
    b = await request.json()
    studio.resolve_comment(pid, b.get("cid", ""), who(request))
    return JSONResponse({"ok": True})


@router.post("/p/{pid}/owners")
def set_owners(request: Request, pid: int, asset: str = Form(...), author: str = Form(""), sme: str = Form(""), reviewer: str = Form("")):
    url = f"/p/{pid}/edit/{asset}"
    if r := deny(request, "owners.assign", url):
        return r
    studio.set_owners(pid, asset, author, sme, reviewer, who(request))
    return back(url, msg="Owners updated")


@router.get("/p/{pid}/develop/tracker.csv")
def tracker(pid: int):
    return Response(
        studio.tracker_csv(pid), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="Asset tracker - Program {pid} (Smartsheet import).csv"'}
    )
