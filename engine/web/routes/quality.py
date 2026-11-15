"""Quality and Release: QA, accessibility record, sampling, deliverables, releases, generated documents."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from ... import docsgen, quality
from ... import spec as specmod
from ...db import Gate, get_record, list_records, log, session
from ..core import back, deny, ppage, tab_of, who

router = APIRouter()


@router.get("/p/{pid}/quality", response_class=HTMLResponse)
def quality_page(request: Request, pid: int):
    tab = tab_of(request, "quality")
    with session() as s:
        qa = get_record(s, pid, "qa_report")
        assets = [r.data for r in list_records(s, pid, "asset")]
        a11y = quality.a11y_records(s, pid)
        lims = quality.limitations(s, pid)
        queue, week = quality.sample_queue(s, pid)
        ssum = quality.sample_summary(s, pid)
        dels = specmod.deliverables(s, pid)
        rels = sorted([(r.key, r.status, r.data) for r in list_records(s, pid, "release")], key=lambda t: [int(x) for x in t[0].split(".")])
        gates = {g.gate_key: g for g in s.query(Gate).filter(Gate.program_id == pid, Gate.gate_key.in_(["client.qa", "client.launch"]))}
    tp = docsgen.build(pid, "testplan") if tab == "qa" else None
    return ppage(
        request,
        pid,
        "quality",
        "quality.html",
        tab=tab,
        qa=qa.data if qa else None,
        assets=assets,
        a11y=a11y,
        lims=lims,
        queue=queue,
        week=week,
        ssum=ssum,
        dels=dels,
        rels=rels,
        gates=gates,
        tp=tp,
    )


@router.post("/p/{pid}/a11y")
async def a11y_save(request: Request, pid: int):
    url = f"/p/{pid}/quality?tab=a11y"
    if r := deny(request, "a11y.record", url):
        return r
    f = dict((await request.form()).items())
    err = quality.save_a11y(pid, f.get("asset", ""), {k: f.get(k, "not tested") for k, _ in quality.AT_TESTS}, f.get("note", ""), who(request))
    return back(url, msg="" if err else "Assistive technology test recorded.", err=err)


@router.post("/p/{pid}/limitation")
def lim_save(request: Request, pid: int, asset: str = Form(""), issue: str = Form(""), criterion: str = Form(""), plan: str = Form(""), due: str = Form("")):
    url = f"/p/{pid}/quality?tab=a11y"
    if r := deny(request, "a11y.record", url):
        return r
    err = quality.save_limitation(pid, asset, issue, criterion, plan, due, who(request))
    return back(url, msg="" if err else "Limitation recorded with its remediation plan.", err=err)


@router.post("/p/{pid}/limitation/close")
def lim_close(request: Request, pid: int, lid: str = Form(...)):
    url = f"/p/{pid}/quality?tab=a11y"
    if r := deny(request, "a11y.record", url):
        return r
    quality.close_limitation(pid, lid, who(request))
    return back(url, msg=f"{lid} remediated.")


@router.post("/p/{pid}/sample")
async def sample_save(request: Request, pid: int):
    url = f"/p/{pid}/quality?tab=sampling"
    if r := deny(request, "sample.score", url):
        return r
    f = dict((await request.form()).items())
    err = quality.save_sample(pid, f.get("key", ""), {c: f.get(c) for c, _ in quality.CRITERIA}, f.get("note", ""), who(request))
    return back(url, msg="" if err else "Sample scored.", err=err)


@router.post("/p/{pid}/deliverable")
def deliverable_act(request: Request, pid: int, code: str = Form(...), action: str = Form(...), note: str = Form("")):
    url = f"/p/{pid}/quality?tab=deliverables"
    if action == "submit":
        if r := deny(request, "deliverable.submit", url):
            return r
        err = specmod.submit_deliverable(pid, code, who(request), note)
        return back(url, msg="" if err else f"{code} submitted to the client. The review window is 5 business days.", err=err)
    if r := deny(request, "deliverable.accept", url):
        return r
    err = specmod.decide_deliverable(pid, code, "accept" if action == "accept" else "return", who(request), note)
    return back(url, msg="" if err else f"{code} {'accepted' if action == 'accept' else 'returned'}.", err=err)


@router.get("/p/{pid}/doc/{key}", response_class=HTMLResponse)
def doc_view(request: Request, pid: int, key: str):
    if key.endswith(".docx"):
        return doc_docx(request, pid, key[:-5])
    if key not in docsgen.DOCS:
        return back(f"/p/{pid}", err="Unknown document")
    d = docsgen.build(pid, key)
    sec = {
        "pmp": "setup",
        "schedule": "setup",
        "guides": "develop",
        "environment": "learner",
        "integration": "learner",
        "testplan": "quality",
        "training": "quality",
        "readiness": "quality",
        "monthly": "improve",
        "sla": "improve",
        "cip": "improve",
        "attd": "trace",
    }[key]
    return ppage(request, pid, sec, "doc.html", tab=None, doc=d, key=key)


@router.get("/p/{pid}/doc/{key}.docx")
def doc_docx(request: Request, pid: int, key: str):
    if key not in docsgen.DOCS:
        return back(f"/p/{pid}", err="Unknown document")
    d = docsgen.build(pid, key)
    with session() as s:
        log(s, pid, who(request), "delivery", f"{d['title']} generated as Word by {who(request)}.")
    return Response(
        docsgen.to_docx(d),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{d["title"]} - Program {pid}.docx"'},
    )
