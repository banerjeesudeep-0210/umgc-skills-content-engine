"""Live co-editing: grid autosave and the Yjs WebSocket relay with per-room edit rights."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import JSONResponse

from ... import auth, collab, edits, rbac
from ... import outline as outlinemod
from ...db import get_record, now, session
from ..core import jdeny, program_visible, who

router = APIRouter()


@router.post("/p/{pid}/grid/{kind}")
async def grid_save(request: Request, pid: int, kind: str):
    body = await request.json()
    rows = body.get("rows", [])
    by = who(request)
    if kind in ("skills", "comps"):
        if r := jdeny(request, "skills.edit"):
            return r
        res = edits.save_skills(pid, rows, by) if kind == "skills" else edits.save_competencies(pid, rows, by)
    elif kind == "outline":
        if r := jdeny(request, "outline.edit"):
            return r
        res = outlinemod.save(pid, rows, by)
    elif kind.startswith("bp-"):
        if r := jdeny(request, "blueprint.edit"):
            return r
        part = kind[3:]
        if part not in ("courses", "modules", "objectives", "assessments"):
            return JSONResponse({"error": "Unknown grid"}, status_code=400)
        res = edits.save_blueprint_part(pid, part, rows, by)
    else:
        return JSONResponse({"error": "Unknown grid"}, status_code=400)
    if res.get("error"):
        return JSONResponse(res, status_code=409)
    res["saved_at"] = now().strftime("%H:%M:%S")
    return JSONResponse(res)


@router.websocket("/collab/{room:path}")
async def collab_ws(ws: WebSocket, room: str):
    u = auth.user_from_cookie(ws.cookies.get(auth.COOKIE))
    if not u:
        await ws.close(code=4401)
        return
    origin = ws.headers.get("origin", "")
    host = ws.headers.get("x-forwarded-host") or ws.headers.get("host", "")
    if origin and urlsplit(origin).netloc != host:  # cross-site WebSocket hijacking
        await ws.close(code=4403)
        return
    room = room.split("?")[0]
    try:
        pid = int(room.split("/")[0][1:])
        if not program_visible(u, pid):
            raise PermissionError
        can_edit = room_can_edit(u, room)
    except Exception:
        await ws.close(code=4404)
        return
    await ws.accept()
    await collab.serve(ws, room, can_edit)


def room_can_edit(u, room) -> bool:
    """Edit rights per room, decided on the server for every connection."""
    parts = room.split("/")
    pid = int(parts[0][1:])
    kind = parts[1]
    with session() as s:
        if kind in ("skills", "comps"):
            return rbac.can(u.role, "skills.edit") and not edits.lock_state(s, pid, "skills")["locked"]
        if kind.startswith("bp-"):
            return rbac.can(u.role, "blueprint.edit") and not edits.lock_state(s, pid, "blueprint")["locked"]
        if kind == "outline":
            return rbac.can(u.role, "outline.edit") and not edits.lock_state(s, pid, "outline")["locked"]
        if kind == "asset":
            a = get_record(s, pid, "asset", parts[2])
            return bool(a) and rbac.can(u.role, "content.edit") and a.data.get("state") not in ("queued", "drafted")
    return False
