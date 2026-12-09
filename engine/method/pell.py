"""Workforce Pell readiness: the 38-criterion rubric from the Sample Cybersecurity Program package (Nov 5, 2026),
scored 0 to 3 from Program evidence, with a person able to set any score, evidence line and action.

Readiness, never eligibility: approval belongs to the Governor and the Secretary of Education. B1 uses Lightcast
occupation data (UMGC's taxonomy) in place of the O*NET Job Zone used in the November rubric.
"""

from __future__ import annotations

from . import saved, view
from .shared import Program, memo

SCORES = {3: "Met", 2: "Met with action", 1: "Designed, proof pending", 0: "Not yet met"}
SECTIONS = [
    ("A", "Federal Workforce Pell eligibility", "Workforce Pell final rule (Federal Register, May 19, 2026), 34 CFR 690.92 to 690.95; 34 CFR 668.5; 34 CFR 600.2"),
    ("B", "State determination", "The state workforce board's Workforce Pell program determination policy for the Program's region"),
    ("C", "Credit hour and academic credit", "34 CFR 600.2 (credit hour); 34 CFR 602.17(g) (identity verification); the institution's credit policies"),
    ("D", "Credit-evaluation packet", "The institution's credit-evaluation packet requirements"),
    ("E", "Academic quality and access", "QM Higher Education Rubric, 7th Edition (alignment only); WCAG 2.1 AA"),
]

# id, criterion, requirement and source
RUBRIC = [
    ("A1", "Program length in weeks", "At least 8 and fewer than 15 weeks of instruction (690.92)"),
    ("A2", "Program length in hours", "150 to 599 clock hours, or 4 to 15 semester hours (690.92)"),
    ("A3", "Not a correspondence course", "Distance education needs regular and substantive interaction; without it the course is correspondence, which is excluded (600.2)"),
    ("A4", "Asynchronous clock hours", "Count only when technology documents 50 of every 60 minutes (600.2)"),
    ("A5", "Recognized credential, stackable and portable", "Program leads to a recognized postsecondary credential (690.93(a))"),
    ("A6", "Academic credit toward a certificate or degree", "Completers receive credit toward at least one certificate or degree (690.93(a))"),
    ("A7", "Completion rate", "At least 70 percent complete within 150 percent of normal time (690.94)"),
    ("A8", "Job placement rate", "At least 70 percent of completers employed in the second quarter after exit (690.94)"),
    ("A9", "Value-added earnings", "Tuition and fees may not exceed completer earnings minus 150 percent of the poverty line (690.95)"),
    ("A10", "Operating history", "Program meets the requirements for 12 months before applying (690.94)"),
    ("A11", "Third-party share", "An ineligible organization may provide no more than 25 percent of the program (668.5)"),
    ("A12", "Offered by an eligible institution", "Program is offered by a Title IV eligible institution"),
    ("B1", "High-skill occupation", "Occupation requires postsecondary training (Lightcast occupation and the state's high-skill list)"),
    ("B2", "High-wage or in-demand occupation", "Median wage above the state median, or top 30 percent of openings with above-average growth"),
    ("B3", "Employer validation", "Letters from 3 or more in-state employers, or a sector partnership or local board letter"),
    ("B4", "State submission", "Submit through the state's program determination process"),
    ("C1", "Federal credit hour", "1 hour of instruction plus 2 hours of out-of-class work per week over about 15 weeks, or the equivalent work (600.2)"),
    ("C2", "Course equivalency", "Learning outcomes match the credit course the credit is mapped to"),
    ("C3", "Prerequisites", "Matches the target course's prerequisite rule"),
    ("C4", "Assessment of learning", "Graded, rubric-based assessment aligned to outcomes"),
    ("C5", "Instructor qualifications", "Instructors meet the institution's faculty standards"),
    ("C6", "Seat time documentation", "Hours are documented for credit conversion"),
    ("C7", "Grading and minimum grade", "Grade needed to earn credit is defined"),
    ("C8", "Student identity verification", "Distance education must verify that the enrolled student does the work (602.17(g))"),
    ("D1", "Syllabi and course materials", "Credit-evaluation packet item"),
    ("D2", "Assessments and grading method", "Credit-evaluation packet item"),
    ("D3", "Faculty credentials", "Credit-evaluation packet item"),
    ("D4", "Seat time", "Credit-evaluation packet item"),
    ("D5", "Sample certificate", "Credit-evaluation packet item"),
    ("D6", "Official completion documentation", "Credit-evaluation packet item"),
    ("D7", "Effective date", "Credit-evaluation packet item"),
    ("D8", "Prerequisites", "Credit-evaluation packet item"),
    ("D9", "On-the-job training", "Credit-evaluation packet item"),
    ("E1", "Quality Matters alignment", "85 percent of points with all Essential Standards met (formal review under the client's subscription)"),
    ("E2", "Measurable, aligned outcomes", "Outcomes are measurable and every assessment maps to them"),
    ("E3", "Accessibility", "WCAG 2.1 AA"),
    ("E4", "Labor-market alignment", "Content aligned to defined skills and workforce roles"),
    ("E5", "Industry credential currency", "Current exam objectives"),
]


def _evaluate(P: Program) -> dict:
    """Score each criterion from what the Program holds. Returns id -> (score, evidence, action, link)."""
    from .crosswalk import status_for
    from .noncredit import clock_hours, credential_alignment, tasks
    from .shared import interaction

    pr, bp, sm = P.pr, P.bp or {}, P.sm or {}
    weeks = P.weeks()
    ch = clock_hours(P) if P.bp else {"total": 0}
    ip = interaction(P) if P.bp else {"ok": False}
    tl = tasks(P) if P.sm else {"employers_full": [], "all": []}
    cw = status_for(P.s, P.pid)
    seat = bp.get("seat_time", {}).get("total_hours") or 0
    assets = P.assets
    validated = bool(assets) and all(a.get("state") == "validated" for a in assets)
    from ..db import list_records

    rels = list_records(P.s, P.pid, "release")
    metrics = sorted([r.data for r in list_records(P.s, P.pid, "metrics")], key=lambda d: [int(x) for x in d["release"].split(".")])
    m = (metrics[-1] if metrics else {}).get("completion", {})
    occ = sm.get("occupation", {})
    team = __import__("engine.studio", fromlist=["team"]).team(P.s, P.pid)["members"]
    creds = [x for x in team if x.get("credentials")]
    ca = credential_alignment(P) if P.bp else {"ok": False, "mapped": 0, "n": 0}
    from .credit import quality_review

    qr = quality_review(P)["complete"]
    e = {}
    e["A1"] = (3 if 8 <= weeks < 15 else 0, f"{weeks} instructional weeks", "" if 8 <= weeks < 15 else "Set 8 to 14 weeks in Setup", "setup?tab=spec")
    ok2 = 150 <= ch["total"] <= 599
    e["A2"] = (3 if ok2 else 0, f"{ch['total']} clock hours in the clock-hour map", "" if ok2 else "Bring the clock-hour map into 150 to 599", "design?tab=timemap")
    e["A3"] = (
        2 if ip["ok"] else 0,
        "Interaction plan: " + ("three or more instructor-initiated touchpoints every week" if ip["ok"] else "incomplete"),
        "Client names the instructor of record" if ip["ok"] else "Complete the interaction plan",
        "design?tab=interaction",
    )
    e["A4"] = (3, "xAPI time-on-task statements recorded for every activity", "None; not needed if credit hours are reported", "learner?tab=integration")
    e["A5"] = (
        3 if pr.get("credential") else 0,
        f"Credential: {pr.get('credential') or 'none named'}",
        "" if pr.get("credential") else "Name the credential in Setup",
        "setup?tab=spec",
    )
    e["A6"] = (
        {"confirmed": 2, "suggested": 1}.get(cw["state"], 0),
        cw["line"],
        "Registrar confirms the credit award" if cw["state"] == "confirmed" else "Confirm the Crosswalk to a credit course",
        "trace?tab=crosswalk",
    )
    if m.get("within_150_pct") is not None and len(metrics) and m.get("learners"):
        a7 = 3 if (m["within_150_pct"] >= 70 and len(rels) and _months(rels) >= 12) else 1
        e["A7"] = (
            a7,
            f"{m['within_150_pct']} percent within 150 percent of time ({m.get('learners')} learners)",
            "" if a7 == 3 else "Collect 12 months of completion data",
            "insights",
        )
    else:
        e["A7"] = (1, "Completion definition set: measured at 100 and 150 percent of expected time", "Collect 12 months of completion data", "setup?tab=spec")
    ps = pr.get("placement_source", "")
    e["A8"] = (
        1 if ps else 0,
        f"Placement data source: {ps}" if ps else "No placement data source recorded",
        "Collect 12 months of placement data" if ps else "Record the placement data source in Setup",
        "setup?tab=spec",
    )
    e["A9"] = (1, "Tuition not yet set", "Set tuition; model it against state earnings data", "")
    e["A10"] = (3 if rels and _months(rels) >= 12 else 1, f"First release {'on file' if rels else 'not yet built'}", "Operate the Program for 12 months", "quality?tab=releases")
    e["A11"] = (2, "Client instructors teach and grade; Magic builds content", "Client financial aid rules on how content licensing and AI tutoring are counted", "")
    e["A12"] = (3, "The client institution offers and awards the credential", "", "")
    e["B1"] = (
        2 if occ.get("lot_occupation_id") else 0,
        f"Lightcast occupation: {occ.get('lot_occupation_name') or occ.get('title') or 'not resolved'}",
        "Confirm against the state's high-skill list",
        "skills?tab=map",
    )
    dem = sm.get("demand_total_region")
    alt = pr.get("demand_evidence", "")
    e["B2"] = (
        2 if (dem or alt) else 0,
        f"{dem} Lightcast postings in {sm.get('region_label', 'the region')}" if dem else (f"{alt}; Lightcast postings connect with the client license" if alt else "No Lightcast postings data"),
        "Restate with state labor-market data in the application",
        "skills?tab=map",
    )
    nfull = len(tl["employers_full"])
    e["B3"] = (
        3 if nfull >= 3 else (1 if nfull else 0),
        f"{nfull} employers validated every task",
        "" if nfull >= 3 else "Collect validation from 3 or more employers (task list) and signed letters",
        "skills?tab=tasks",
    )
    e["B4"] = (1, "Submission planned after 12 months of data", "Confirm the state's submission windows; prepare the packet", "")
    e["C1"] = (3 if seat >= 45 else 1, f"{seat} learner hours support {int(seat // 45)} semester credits at 45 hours each", "", "design?tab=timemap")
    e["C2"] = ({"confirmed": 3, "suggested": 2}.get(cw["state"], 0), cw["line"], "" if cw["state"] == "confirmed" else "Confirm the Crosswalk pairings", "trace?tab=crosswalk")
    e["C3"] = (2, "Readiness diagnostic and Week 1 foundations", "The institution decides whether this satisfies the prerequisite", "")
    cov = bp.get("coverage", {}).get("all_passed")
    e["C4"] = (
        3 if cov else 2,
        f"{len(P.assessments)} assessments; coverage rules {'pass' if cov else 'not all passing'}",
        "" if cov else "Fix coverage gaps",
        "design?tab=coverage",
    )
    e["C5"] = (2, f"{len(creds)} team members with credentials on file", "Name instructors and file credentials", "setup?tab=team")
    e["C6"] = (3 if seat else 0, f"{seat} hours by component (seat time)", "", "design?tab=coverage")
    e["C7"] = (2, f"{pr.get('pass_mark')} percent or better earns credit", "Registrar confirms the grading rule", "setup?tab=spec")
    e["C8"] = (2, "Single sign-on; proctored practice exam; recorded capstone briefing", "Apply the institution's identity verification policy", "")
    e["D1"] = (3 if validated else 2, f"Blueprint and {len(assets)} built assets", "" if validated else "Finish validation of every asset", "develop?tab=board")
    e["D2"] = (3 if P.assessments else 0, f"{len(P.assessments)} assessments with grading method and completion definition", "", "trace?tab=attd")
    e["D3"] = (3 if creds else 2, f"{len(creds)} credential records", "" if creds else "Add named instructor CVs", "setup?tab=team")
    e["D4"] = (3 if seat else 0, f"{seat} hours by component", "", "trace?tab=attd")
    e["D5"] = (1, "Planned for the build phase", "Produce the certificate and badge mock-up", "")
    e["D6"] = (2, "LMS grade record and xAPI completion statement", "Confirm the transcript or record format with the registrar", "")
    e["D7"] = (3 if rels else 1, "First release on file" if rels else "Set at launch", "" if rels else "Set the date at launch", "quality?tab=releases")
    e["D8"] = (3, "Documented in the credit-evaluation packet", "", "trace?tab=attd")
    e["D9"] = (3, "None (0 hours)", "", "")
    e["E1"] = (3 if qr else 2, "Our QM-aligned review complete" if qr else "Alignment mapped to our QM-aligned checklist", "" if qr else "Formal QM review after the build", "")
    e["E2"] = (3 if cov and P.objectives else 2, f"{len(P.objectives)} objectives with Bloom levels; traceability matrix", "", "trace?tab=explorer")
    e["E3"] = (
        3 if validated else 2,
        "Accessibility gate passed on every asset" if validated else "Accessibility designed in; gate pending",
        "" if validated else "Publish the accessibility conformance report after QA",
        "quality?tab=a11y",
    )
    live = sm.get("demand_mode") == "live"
    e["E4"] = (
        3 if live else 2,
        f"{len(P.skills)} skills, each traced to Lightcast",
        "" if live else "Run the licensed Lightcast postings pull to confirm priorities",
        "skills?tab=map",
    )
    e["E5"] = (3 if ca["ok"] else 2, f"{ca['mapped']} of {ca['n']} exam objectives mapped", "" if ca["ok"] else "Map the remaining exam objectives", "develop?tab=credential")
    return e


def _months(rels) -> int:
    import datetime as dt

    try:
        first = min(dt.datetime.fromisoformat(r.data["created_at"].rstrip("Z")) for r in rels)
    except Exception:
        return 0
    return (dt.datetime.utcnow() - first).days // 30


@memo
def rubric(P: Program) -> dict:
    auto = _evaluate(P)
    over = (saved(P.s, P.pid, "readiness") or {}).get("criteria", {})
    rows = []
    for cid, label, req in RUBRIC:
        sc, ev, act, link = auto[cid]
        o = over.get(cid)
        row = {"id": cid, "section": cid[0], "label": label, "req": req, "auto": sc, "score": sc, "evidence": ev, "action": act, "link": link, "override": o}
        if o:
            row.update(score=int(o["score"]), evidence=o.get("evidence") or ev, action=o.get("action", act))
        row["meaning"] = SCORES[row["score"]]
        rows.append(row)
    secs = []
    for k, name, src in SECTIONS:
        rs = [r for r in rows if r["section"] == k]
        secs.append({"key": k, "name": name, "source": src, "rows": rs, "points": 3 * len(rs), "score": sum(r["score"] for r in rs)})
    total = sum(r["score"] for r in rows)
    return {
        "rows": rows,
        "sections": secs,
        "total": total,
        "points": 3 * len(rows),
        "pct": round(100 * total / (3 * len(rows))),
        "zeros": [r for r in rows if r["score"] == 0],
        "credit_ready": all(r["score"] >= 2 for r in rows if r["section"] in "CD"),
        "counts": {k: sum(1 for r in rows if r["score"] == k) for k in (3, 2, 1, 0)},
    }


def by_id(P: Program) -> dict:
    return {r["id"]: r for r in rubric(P)["rows"]}


@view("quality", "gate_check")
def v_gate(s, pid, profile, request):
    from .gate import evaluate

    P = Program(s, pid, profile)
    g = evaluate(P)
    ctx = {"tpl": "method/gate_check.html", "g": g}
    if profile.get("release_detail") == "pell_rubric":
        ctx["rubric"] = rubric(P)
        ctx["scores"] = SCORES
    else:
        from .credit import quality_review

        ctx["qr"] = quality_review(P)
    return ctx
