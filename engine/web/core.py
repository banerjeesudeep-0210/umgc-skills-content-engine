"""Shared web layer: templates, product navigation, permission helpers, page context and shared-grid helpers.

Routers import from here; nothing here registers routes.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from .. import collab, config, quality, rbac
from ..db import Gate, Job, Program, ProgramMember, list_records, now, session
from ..orchestrator import GATES, STAGES, VALIDATION_GATES

HERE = Path(__file__).parent
T = Jinja2Templates(directory=str(HERE / "templates"))


def _short_title(t) -> str:
    """'Lab clinic: finding orphaned access' -> 'Finding orphaned access'."""
    s = str(t or "").split(": ", 1)[-1].strip()
    return s[:1].upper() + s[1:]


def _nocite(t) -> str:
    """Source tags a model wrote inline ('[SRC-EXAM]') are shown as citation chips instead."""
    import re

    return re.sub(r"\s*\[(?:SRC|src)-[A-Za-z0-9-]+\]", "", str(t or "")).strip()


T.env.filters["short_title"] = _short_title


def _media_svg(alt):
    from markupsafe import Markup

    from ..content_html import diagram_svg

    return Markup(diagram_svg(alt or ""))


T.env.filters["media_svg"] = _media_svg
T.env.filters["nocite"] = _nocite


def _asset_version() -> str:
    """Changes whenever a stylesheet or script in /static changes, so browsers never keep an old look after a deploy."""
    import hashlib

    h = hashlib.sha256()
    for f in sorted((HERE / "static").glob("*.*")):
        if f.suffix in (".css", ".js", ".svg"):
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


ASSET_V = _asset_version()
T.env.globals.update(
    config=config,
    ASSET_V=ASSET_V,
    STAGES=STAGES,
    VALIDATION_GATES=VALIDATION_GATES,
    GATES=GATES,
    enumerate=enumerate,
    sorted=sorted,
    len=len,
    json=json,
    dict=dict,
    round=round,
    max=max,
    min=min,
    sum=sum,
    any=any,
    all=all,
    list=list,
    str=str,
    int=int,
    ROLES=rbac.ROLES,
    LABELS=rbac.LABELS,
    PERMS=rbac.PERMS,
    CRITERIA=quality.CRITERIA,
    stage_index=lambda st: [k for k, _ in STAGES].index(st) if st in dict(STAGES) else 0,
    AT_TESTS=quality.AT_TESTS,
)


def program_visible(u, pid: int) -> bool:
    """Magic roles and the Administrator see every Program; client roles see only Programs they are members of."""
    if u is None:
        return False
    with session() as s:
        if s.get(Program, pid) is None:
            return False
        if rbac.org_of(u.role) != "Client":
            return True
        return s.query(ProgramMember).filter(ProgramMember.program_id == pid, ProgramMember.user_id == u.id).first() is not None


def visible_program_ids(u) -> set[int] | None:
    """The Programs this person sees in lists: archived Programs are hidden from everyone (still reachable by link)."""
    if u is None:
        return set()
    with session() as s:
        live = {p.id for p in s.execute(select(Program)).scalars() if not (p.brief or {}).get("archived")}
        if rbac.org_of(u.role) != "Client":
            return live
        return live & {m.program_id for m in s.query(ProgramMember).filter(ProgramMember.user_id == u.id)}


SECTIONS = [
    ("overview", "Overview", "", None),
    ("setup", "Setup", "/setup", None),
    ("skills", "Skills Studio", "/skills", 1),
    ("design", "Design Studio", "/design", 2),
    ("develop", "Development Studio", "/develop", 3),
    ("quality", "Quality and Release", "/quality", 4),
    ("learner", "Learner Experience", "/learner", 6),
    ("insights", "Insights", "/insights", 7),
    ("improve", "Improvement", "/improve", 8),
    ("trace", "Traceability", "/trace", None),
    ("audit", "Audit", "/audit", None),
]
SECTION_GROUP = {
    "overview": "Plan",
    "setup": "Plan",
    "skills": "Make",
    "design": "Make",
    "develop": "Make",
    "quality": "Make",
    "learner": "Run",
    "insights": "Run",
    "improve": "Run",
    "trace": "Evidence",
    "audit": "Evidence",
}

# Sections with more than five pages show them in named groups in the Program menu, so every page stays one click away
# without a long flat list. Keys a methodology adds land in the group that names them; anything unnamed joins the last group.
TAB_GROUPS = {
    "skills": [("Define", ["outcomes", "cbe", "competencies"]), ("Map", ["sources", "map", "tasks"]), ("Approve", ["validation"])],
    "design": [
        ("Structure", ["courses", "modules", "objectives", "assessments"]),
        ("Method", ["competency_map", "sequence", "alignment", "bloom", "mastery", "equivalency"]),
        ("Time and interaction", ["timemap", "interaction"]),
        ("Checks", ["coverage", "reuse", "gate"]),
    ],
    "develop": [("Plan", ["outline", "weekly"]), ("Build", ["board", "templates", "credential", "kit", "diagnostics"]), ("Review", ["reviews", "comments", "guides"])],
    "quality": [("Assure", ["qa", "a11y", "sampling", "gate_check"]), ("Accept and release", ["deliverables", "releases", "catalog"])],
    "insights": [("Performance", ["dashboard", "course", "path"]), ("Learners and reports", ["learners", "demographics", "reports"])],
}


def grouped_tabs(section, tabs):
    """[(group label or '', [(key, label), ...]), ...] in the methodology's own order within each group."""
    spec = TAB_GROUPS.get(section)
    if not spec or len(tabs) <= 5:
        return [("", list(tabs))]
    out = [(g, [t for t in tabs if t[0] in keys]) for g, keys in spec]
    named = {k for _, keys in spec for k in keys}
    rest = [t for t in tabs if t[0] not in named]
    if rest:
        out[-1] = (out[-1][0], out[-1][1] + rest)
    return [(g, ts) for g, ts in out if ts]


TABS = {
    "setup": [("spec", "Program specification"), ("methodology", "Methodology profile"), ("team", "Team and SMEs"), ("schedule", "Schedule and milestones")],
    "skills": [("sources", "Sources"), ("map", "Skills map"), ("competencies", "Competencies"), ("validation", "Validation and Gate 1")],
    "design": [
        ("courses", "Courses"),
        ("modules", "Modules"),
        ("objectives", "Objectives"),
        ("assessments", "Assessments"),
        ("coverage", "Coverage and seat time"),
        ("reuse", "Reuse"),
        ("gate", "Gate 2"),
    ],
    "develop": [("outline", "Module outline"), ("weekly", "Weekly map"), ("board", "Assets"), ("reviews", "Review gates"), ("comments", "Comments"), ("guides", "Guides")],
    "quality": [
        ("qa", "QA and test plan"),
        ("a11y", "Accessibility record"),
        ("sampling", "Quality sampling"),
        ("deliverables", "Deliverables and acceptance"),
        ("releases", "Releases"),
        ("catalog", "Catalog listing"),
    ],
    "learner": [("preview", "Learner preview"), ("progress", "My progress"), ("tutor", "AI tutor"), ("integration", "Integration")],
    "insights": [("dashboard", "Program"), ("course", "By Course"), ("path", "Learning path"), ("learners", "Learners"), ("reports", "Reports"), ("demographics", "Demographics")],
    "improve": [("tickets", "Tickets"), ("cycle", "Maintenance cycle"), ("refresh", "Lightcast refresh"), ("recurring", "Recurring reports"), ("releases", "Maintenance releases")],
    "trace": [("explorer", "Trace explorer"), ("workbook", "Workbook"), ("attd", "Credit evaluation packet"), ("exports", "Exports")],
    "audit": [("activity", "Activity"), ("history", "Version history"), ("api", "API calls")],
}


def U(request):
    return request.state.user


def can(request, perm):
    u = U(request)
    return bool(u and rbac.can(u.role, perm))


def who(request):
    u = U(request)
    return u.name if u else ""


def role(request):
    u = U(request)
    return u.role if u else ""


def _r(url):
    return RedirectResponse(url, status_code=303)


def back(url, msg="", err=""):
    sep = "&" if "?" in url else "?"
    if err:
        return _r(f"{url}{sep}err={quote(err)}")
    return _r(f"{url}{sep}msg={quote(msg)}" if msg else url)


def deny(request, perm, url):
    """Server-side permission check for a form post. Returns a redirect with the reason, or None."""
    if can(request, perm):
        return None
    return back(url, err=f"Your role ({role(request)}) cannot do this: {rbac.LABELS.get(perm, perm)}.")


def jdeny(request, perm):
    if can(request, perm):
        return None
    return JSONResponse({"error": f"Your role ({role(request)}) cannot do this: {rbac.LABELS.get(perm, perm)}."}, status_code=403)


def base_ctx(request, **kw):
    d = {"request": request, "flash": request.query_params.get("msg", ""), "err": request.query_params.get("err", ""), "user": U(request), "can": lambda perm: can(request, perm)}
    d.update(kw)
    return d


def page(request, tpl, **kw):
    return T.TemplateResponse(request, tpl, base_ctx(request, **kw))


def next_step(s, p, r):
    """The one thing that should happen next on this Program, and who does it."""
    gates = list(s.execute(select(Gate).where(Gate.program_id == p.id, Gate.status == "pending")).scalars())
    client = [g for g in gates if g.kind != "validation"]
    val = [g for g in gates if g.kind == "validation"]
    jobs = s.query(Job).filter(Job.program_id == p.id, Job.status.in_(["queued", "running"])).count()
    link = {
        "magic.employers": "/skills?tab=validation",
        "client.skills_map": "/skills?tab=validation",
        "client.blueprint": "/design?tab=gate",
        "magic.outline": "/develop?tab=outline",
        "client.prototype": "/develop?tab=reviews",
        "client.sprint1": "/develop?tab=reviews",
        "client.sprint2": "/develop?tab=reviews",
        "client.qa": "/quality?tab=qa",
        "client.launch": "/quality?tab=releases",
    }
    if p.status == "paused":
        return {"text": "The Program is paused. Resume it from the Overview.", "href": "", "owner": rbac.PM, "yours": rbac.can(r, "program.pause")}
    if client:
        g = client[0]
        perm = rbac.gate_perm(g.kind, None)
        return {"text": g.label, "href": link.get(g.gate_key, ""), "owner": g.owner_role, "yours": rbac.can(r, perm)}
    if val:
        n = Counter(g.evidence.get("gate") for g in val)
        gno = min(n)
        return {
            "text": f"{len(val)} validation decision(s) waiting; first: Gate {gno} {VALIDATION_GATES[gno][0]} on {n[gno]} asset(s)",
            "href": f"/develop?tab=reviews&gate={gno}",
            "owner": VALIDATION_GATES[gno][1],
            "yours": rbac.can(r, f"gate.val{gno}"),
        }
    authors = [a for a in list_records(s, p.id, "asset") if a.data.get("state") == "author"]
    if authors:
        return {
            "text": f"{len(authors)} asset(s) returned to their author for revision",
            "href": "/develop?tab=board&state=author",
            "owner": "Instructional Designer or SME",
            "yours": rbac.can(r, "content.edit"),
        }
    tickets = [t for t in list_records(s, p.id, "ticket") if t.data["status"] == "proposed"]
    if tickets:
        return {
            "text": f"{len(tickets)} improvement ticket(s) waiting for a decision",
            "href": "/improve?tab=tickets",
            "owner": "Magic PM, or client for material changes",
            "yours": rbac.can(r, "ticket.routine") or rbac.can(r, "ticket.material"),
        }
    if jobs:
        return {"text": f"Workers are on it: {jobs} job(s) running. This page updates as they finish.", "href": "", "owner": "Studio workers", "yours": False}
    if p.release_version:
        return {"text": f"Release {p.release_version} is live. Monitor Insights; the monthly scan raises tickets.", "href": "/insights", "owner": "Magic PM", "yours": True}
    return {"text": "Nothing waiting.", "href": "", "owner": "", "yours": False}


def pctx(request, pid, section, tab=None, **kw):
    with session() as s:
        p = s.get(Program, pid)
        if p is None:
            return None
        pend = list(s.execute(select(Gate).where(Gate.program_id == pid, Gate.status == "pending")).scalars())
        from .. import methodology

        cached = getattr(request.state, "profile", None)
        profile = cached if cached and cached.get("_pid") == pid else methodology.definition(s, p)
        credit = profile["program_type"] == "credit"  # kept for older templates; new code reads profile
        secs = [(k, methodology.section_label(profile, k, lbl), path, n) for k, lbl, path, n in SECTIONS]
        d = base_ctx(
            request,
            p=p,
            section=section,
            tab=tab,
            tabs=(tabs_ := section_tabs(section, profile)),
            tab_groups=grouped_tabs(section, tabs_),
            profile=profile,
            mv=_method_view(s, pid, section, tab, profile, request),
            sections=secs,
            groups=SECTION_GROUP,
            credit=credit,
            pending_client=sum(1 for g in pend if g.kind != "validation"),
            pending_val=sum(1 for g in pend if g.kind == "validation"),
            jobs_open=s.query(Job).filter(Job.program_id == pid, Job.status.in_(["queued", "running"])).count(),
            jobs_failed=s.query(Job).filter(Job.program_id == pid, Job.status == "failed").count(),
            tickets_open=sum(1 for t in list_records(s, pid, "ticket") if t.data["status"] == "proposed"),
            nxt=next_step(s, p, role(request)),
            stage_idx=[k for k, _ in STAGES].index(p.stage) if p.stage in dict(STAGES) else 0,
            program_hours=_program_hours(s, pid),
        )
    d.update(kw)
    return d


def _program_hours(s, pid):
    try:
        from ..spec import get_spec, total_hours

        return total_hours(get_spec(s, pid))
    except Exception:
        return None


def _method_view(s, pid, section, tab, profile, request):
    """Context for a methodology tab (task list, time map, Crosswalk and the rest), or None for the section's own tabs."""
    if not tab or tab not in {k for k, _ in section_tabs(section, profile)}:
        return None
    from .. import method

    return method.context(s, pid, section, tab, profile, request)


def ppage(request, pid, section, tpl, tab=None, **kw):
    d = pctx(request, pid, section, tab, **kw)
    if d is None:
        return Response("Program not found", status_code=404)
    return T.TemplateResponse(request, tpl, d)


def section_tabs(section, profile=None):
    """Tabs for a section, as the Program's methodology profile shapes them."""
    from .. import methodology

    return methodology.tabs(profile or methodology.SEED_BY_KEY[methodology.DEFAULT_KEY], section, TABS.get(section, []))


def tab_of(request, section, profile=None):
    if profile is None and request.path_params.get("pid"):
        profile = getattr(request.state, "profile", None)
        if profile is None:
            from .. import methodology

            try:
                profile = methodology.for_pid(int(request.path_params["pid"]))
                request.state.profile = dict(profile, _pid=int(request.path_params["pid"]))
            except Exception:
                profile = None
    t = request.query_params.get("tab")
    keys = [k for k, _ in section_tabs(section, profile)]
    return t if t in keys else (keys[0] if keys else None)


def grid_room(s, pid, kind, rec):
    """A room per record generation: regenerating the record from a worker starts a fresh room."""
    d = rec.data
    gen = d.get("_gen")
    if not gen:
        gen = int(now().timestamp())
        d = dict(d)
        d["_gen"] = gen
        rec.data = d
        s.flush()
    return f"p{pid}/{kind}/{rec.id}-{gen}"


def seeded(request, room):
    return collab.claim_seed(room, who(request))


def grid_spec(request, s, pid, kind, rec, columns, rows, perm, locked_):
    room = grid_room(s, pid, kind, rec)
    editable = can(request, perm) and not locked_
    return {
        "room": room,
        "columns": columns,
        "rows": rows,
        "editable": editable,
        "canSeed": False,
        "save": f"/p/{pid}/grid/{kind}",
        "user": {"name": who(request), "role": role(request)},
    }


def claim(request, grid):
    """Decide who seeds an empty room. Runs after the page's own session commits (SQLite allows one writer)."""
    if grid and grid["editable"]:
        grid["canSeed"] = seeded(request, grid["room"])
    return grid
