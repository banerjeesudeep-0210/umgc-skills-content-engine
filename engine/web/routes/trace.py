"""Traceability: explorer, workbook, credit evaluation packet, exports."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from ... import docsgen, exports
from ...db import get_record, list_records, session
from ..core import ppage, tab_of

router = APIRouter()


def _wb_preview(pid: int, sheet: str | None, limit: int = 14):
    """The first rows of one sheet, read back from the same workbook the download builds."""
    import io

    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(exports.workbook(pid)), read_only=True)
    names = wb.sheetnames
    pick = sheet if sheet in names else ("Trace_Matrix" if "Trace_Matrix" in names else names[0])
    ws = wb[pick]
    rows, total = [], 0
    for r in ws.iter_rows(values_only=True):
        total += 1
        if len(rows) <= limit:
            rows.append(["" if v is None else str(v) for v in r])
    return {"sheets": names, "sheet": pick, "header": rows[0] if rows else [], "rows": rows[1:], "total": max(total - 1, 0)}


@router.get("/p/{pid}/trace", response_class=HTMLResponse)
def trace(request: Request, pid: int, skill: str | None = None, assessment: str | None = None, sheet: str | None = None, full: int = 0, part: int = 0):
    tab = tab_of(request, "trace")
    with session() as s:
        sm = get_record(s, pid, "skills_map")
        bp = get_record(s, pid, "blueprint")
        assets = {r.key: r.data for r in list_records(s, pid, "asset")}
        rels = sorted([r.key for r in list_records(s, pid, "release")], key=lambda k: [int(x) for x in k.split(".")])
    attd = docsgen.build(pid, "attd") if tab == "attd" else None
    wbp = _wb_preview(pid, sheet, 400 if full else 14) if tab == "workbook" else None
    if wbp:
        wbp["full"] = bool(full)
        wbp["part"] = part
        n = len(wbp["header"])
        if part and n > 22:
            # wide sheets in two halves; the first two columns (the row keys) repeat in each half
            half = 2 + (n - 2 + 1) // 2
            keep = list(range(2)) + (list(range(2, half)) if part == 1 else list(range(half, n)))
            wbp["header"] = [wbp["header"][i] for i in keep]
            wbp["rows"] = [[r[i] if i < len(r) else "" for i in keep] for r in wbp["rows"]]
    if not (sm and bp):
        return ppage(request, pid, "trace", "trace.html", tab=tab, ready=False, attd=attd, rels=rels, wbp=wbp)
    sm, bp = sm.data, bp.data
    skills_ = {k["skill_id"]: k for k in sm["skills"]}
    comps = {c["competency_id"]: c for c in sm["competencies"]}
    objs = {o["objective_id"]: o for o in bp["objectives"]}
    down = up = None
    if skill and skill in skills_:
        sk = skills_[skill]
        mods = [(c, m) for c in bp["courses"] for m in c["modules"] if skill in m.get("skill_ids", [])]
        asm = [a for a in bp["assessments"] if skill in a.get("measured", []) + a.get("practiced", [])]
        items, rubric = [], []
        for a in asm:
            ad = assets.get(f"A-{a['assessment_id']}")
            if ad and ad["revisions"].get(str(ad["revision"])):
                c = ad["revisions"][str(ad["revision"])]
                items += [(a["assessment_id"], it) for it in c.get("items", []) if it.get("skill_id") == skill]
                rubric += [(a["assessment_id"], r) for r in c.get("rubric", []) if r.get("skill_id") == skill]
        down = {
            "skill": sk,
            "competency": comps.get(sk.get("competency_id")),
            "objectives": [o for o in bp["objectives"] if skill in o.get("skill_ids", [])],
            "modules": mods,
            "assessments": asm,
            "items": items,
            "rubric": rubric,
            "occupation": sm["occupation"],
            "tm": bp["trace_matrix"].get(skill, {}),
        }
    if assessment:
        a = next((x for x in bp["assessments"] if x["assessment_id"] == assessment), None)
        if a:
            ad = assets.get(f"A-{assessment}")
            up = {
                "assessment": a,
                "objectives": [objs[o] for o in a.get("objective_ids", []) if o in objs],
                "skills": [skills_[k] for k in a.get("measured", []) if k in skills_],
                "practiced": [skills_[k] for k in a.get("practiced", []) if k in skills_],
                "content": ad["revisions"].get(str(ad["revision"])) if ad else None,
                "occupation": sm["occupation"],
                "comps": comps,
            }
    return ppage(request, pid, "trace", "trace.html", tab=tab, ready=True, sm=sm, bp=bp, down=down, up=up, skill=skill, assessment=assessment, attd=attd, rels=rels, wbp=wbp)


@router.get("/p/{pid}/download/workbook")
def dl_workbook(pid: int):
    return Response(
        exports.workbook(pid),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Traceability Workbook - Program {pid}.xlsx"'},
    )


@router.get("/p/{pid}/download/trace.json")
def dl_trace(pid: int):
    return Response(exports.trace_json(pid), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="trace-program-{pid}.json"'})


@router.get("/p/{pid}/download/package/{version}")
def dl_package(pid: int, version: str):
    return Response(exports.package(pid, version), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="Program {pid} release {version}.zip"'})
