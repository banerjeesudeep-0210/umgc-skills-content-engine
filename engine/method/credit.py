"""Profile B depth: alignment map, Bloom leveling, workload calculator on UMGC Policy 160.00, equivalency record,
course quality review (our QM-aligned checklist) and the instructor kit. AI suggests; faculty decide."""

from __future__ import annotations

import math

from . import check, criterion, saved, view
from .shared import BLOOM_ORDER, Program, interaction, memo, rank

CATS = [
    ("activities", "Assigned activities"),
    ("reading", "Reading course content (syllabus excluded)"),
    ("faculty", "Faculty time answering student questions"),
    ("conference", "Online conference activities"),
]


# ---------------------------------------------------------------- alignment map
@memo
def alignment(P: Program) -> dict:
    links = (saved(P.s, P.pid, "alignment") or {}).get("links", {})
    oc = P.outcome_checks()
    mods = P.modules
    rows, linked = [], set()
    for o in oc:
        sids = {x[0] for x in o["skills"]}
        extra = set(links.get(str(o["n"]), []))
        assess = [a for a in P.assessments if sids & set(a.get("measured", [])) or a["assessment_id"] in extra]
        linked |= {a["assessment_id"] for a in assess}
        acts = [m for m in mods if sids & set(m.get("skill_ids", []))]
        mats = [a for a in P.assets if a.get("type") == "lesson" and sids & set(a.get("skill_ids", []))]
        rows.append({"o": o, "assessments": assess, "activities": acts, "materials": mats, "extra": sorted(extra), "gap": not assess})
    orphans = [a for a in P.assessments if a["assessment_id"] not in linked]
    return {"rows": rows, "orphans": orphans, "gaps": [r for r in rows if r["gap"]], "ok": bool(rows) and not orphans and not any(r["gap"] for r in rows)}


@view("design", "alignment")
def v_alignment(s, pid, profile, request):
    P = Program(s, pid, profile)
    if not P.bp:
        return {"tpl": "method/empty.html", "what": "the Blueprint"}
    if profile["design_templates"]["sequence"] == "mastery":
        from .cbe import cbe_alignment

        return {"tpl": "method/alignment_cbe.html", "al": cbe_alignment(P)}
    return {"tpl": "method/alignment.html", "al": alignment(P), "assessments": P.assessments}


@check("alignment_complete")
def c_alignment(P):
    al = alignment(P)
    msg = "Every outcome has an assessment and every assessment has an outcome"
    if not al["ok"]:
        msg = f"{len(al['gaps'])} outcomes without an assessment; {len(al['orphans'])} assessments without an outcome"
    return al["ok"], msg, "design?tab=alignment"


@criterion("qr_alignment")
def r_alignment(P):
    if P.profile["design_templates"]["sequence"] == "mastery":
        from .cbe import cbe_alignment

        al = cbe_alignment(P)
        return al["ok"], al["summary"], "design?tab=alignment"
    ok, msg, link = c_alignment(P)
    return ok, msg, link


@check("outcome_measurable")
def c_measurable(P):
    oc = P.outcome_checks()
    bad = [o for o in oc if not o["measurable"]]
    return bool(oc) and not bad, (f"All {len(oc)} outcomes measurable" if not bad else f"{len(bad)} outcomes need an observable verb"), "skills?tab=outcomes"


# ---------------------------------------------------------------- Bloom leveling
@memo
def bloom(P: Program) -> dict:
    objs = P.objectives
    oc = P.outcome_checks()
    weeks = []
    for c in P.courses:
        lv = [objs[o]["bloom_level"] for a in P.assessments if a.get("course_id") == c["course_id"] for o in a.get("objective_ids", []) if o in objs]
        mx = max(lv, key=rank) if lv else None
        weeks.append({"c": c, "levels": sorted(set(lv), key=rank), "max": mx, "r": rank(mx)})
    dips = [weeks[i]["c"]["course_id"] for i in range(1, len(weeks)) if weeks[i]["r"] and weeks[i]["r"] < max(w["r"] for w in weeks[:i])]
    top = max([o["bloom"] for o in oc if o["bloom"] in BLOOM_ORDER], key=rank, default=None)
    caps = [a for a in P.assessments if a.get("type") == "capstone"]
    cap_lv = max([objs[o]["bloom_level"] for a in caps for o in a.get("objective_ids", []) if o in objs], key=rank, default=None)
    cap_low = bool(top and caps and rank(cap_lv) < rank(top))
    sugg = []
    if cap_low:
        sugg.append(
            f"Raise the capstone to the {top} level (for example, the learner {top.lower()}s a solution and defends it). Edit the capstone's objective in the Objectives grid."
        )
    for d in dips:
        sugg.append(f"Week {d}: the highest level falls below an earlier week. Consider moving recall items earlier or adding an {weeks[-1]['max'] or 'Apply'}-level task.")
    return {
        "weeks": weeks,
        "outcomes": oc,
        "top": top,
        "cap_level": cap_lv,
        "cap_low": cap_low,
        "dips": dips,
        "ok": not dips and not cap_low,
        "suggestions": sugg,
        "order": BLOOM_ORDER,
    }


@view("design", "bloom")
def v_bloom(s, pid, profile, request):
    P = Program(s, pid, profile)
    if not P.bp:
        return {"tpl": "method/empty.html", "what": "the Blueprint"}
    return {"tpl": "method/bloom.html", "bl": bloom(P)}


@check("bloom_rising")
def c_bloom(P):
    b = bloom(P)
    return b["ok"], ("Levels rise across weeks; the capstone meets the top outcome level" if b["ok"] else " ".join(b["suggestions"])[:240]), "design?tab=bloom"


# ---------------------------------------------------------------- workload calculator (Policy 160.00)
def hours_range(P: Program) -> tuple:
    lo, hi = P.profile.get("hours_per_credit_min", 42), P.profile.get("hours_per_credit_max", 45)
    cr = P.credits()
    return lo, hi, cr, round(lo * cr, 1), round(hi * cr, 1)


@memo
def workload(P: Program) -> dict:
    sv = saved(P.s, P.pid, "workload") or {}
    over = sv.get("rows", {})
    seat = {r["course_id"]: r for r in (P.bp or {}).get("seat_time", {}).get("rows", [])}
    live = interaction(P)["live_hours"]
    rows = []
    for c in P.courses:
        st = seat.get(c["course_id"], {})
        conf = live.get(c["course_id"], 0.0)
        d = {
            "activities": round(max(0.0, float(st.get("online", 0)) + float(st.get("practice", 0)) - conf - 0.5), 1),
            "reading": round(float(st.get("reading", 0)), 1),
            "faculty": 0.5,
            "conference": conf,
        }
        d.update({k: float(v) for k, v in over.get(c["course_id"], {}).items() if k in d})
        d["total"] = round(sum(d[k] for k, _ in CATS), 1)
        rows.append({"course_id": c["course_id"], "name": c["name"], "edited": c["course_id"] in over, **d})
    lo, hi, cr, tmin, tmax = hours_range(P)
    total = round(sum(r["total"] for r in rows), 1)
    state = "within" if tmin <= total <= tmax else ("under" if total < tmin else "over")
    drivers, fix = [], ""
    if state != "within" and rows:
        srt = sorted(rows, key=lambda r: r["total"], reverse=(state == "over"))
        drivers = srt[: max(1, len(rows) // 3)]
        delta = round((tmin - total) if state == "under" else (total - tmax), 1)
        per = round(delta / len(drivers), 1)
        fix = (
            f"{'Add' if state == 'under' else 'Remove'} about {per} hours of assigned activities in "
            + ", ".join(d["course_id"] for d in drivers)
            + f" ({delta} hours in all). A person decides."
        )
    weeks = P.weeks()
    return {
        "rows": rows,
        "cats": CATS,
        "total": total,
        "sums": {k: round(sum(r[k] for r in rows), 1) for k, _ in CATS},
        "lo": lo,
        "hi": hi,
        "credits": cr,
        "tmin": tmin,
        "tmax": tmax,
        "state": state,
        "ok": state == "within" and cr > 0,
        "drivers": drivers,
        "fix": fix,
        "weekly": round(total / max(1, weeks), 1),
        "weeks": weeks,
        "basis": sv.get("basis", "Estimated from word counts, media minutes and task time in the Blueprint; conference hours from the interaction plan."),
        "policy": P.profile.get("credit_hour_policy", {}),
        "equivalency": equivalency_record(P, total),
    }


def equivalency_record(P: Program, total: float) -> dict:
    eq = saved(P.s, P.pid, "equivalency")
    current = bool(eq and abs(float(eq.get("total", -1)) - total) < 0.05)
    return {"rec": eq, "current": current}


@check("workload_range")
def c_workload(P):
    w = workload(P)
    return w["ok"], f"{w['total']} hours for {w['credits']:g} credits (range {w['tmin']} to {w['tmax']})", "design?tab=timemap"


@criterion("qr_workload")
def r_workload(P):
    if P.profile["design_templates"]["time_map"] == "pacing_guide":
        from .cbe import pacing

        pg = pacing(P)
        ok, total = pg["ok"], pg["total"]
        rng = f"{pg['tmin']} to {pg['tmax']}"
    else:
        w = workload(P)
        ok, total, rng = w["ok"], w["total"], f"{w['tmin']} to {w['tmax']}"
    eq = equivalency_record(P, total)
    if ok and eq["current"]:
        return True, f"{total} hours, range {rng}; equivalency record approved by {eq['rec']['by']}", "design?tab=timemap"
    if ok:
        return None, f"{total} hours, range {rng}; equivalency record not yet approved", "design?tab=timemap"
    return False, f"{total} hours, outside {rng}", "design?tab=timemap"


# ---------------------------------------------------------------- course quality review (our QM-aligned checklist)
REVIEW = [
    ("overview", "Course overview", "Learners can see how to start, what is expected and how the Course is organized.", None),
    ("intro", "Course overview", "The instructor invites introductions in the first week.", "intro"),
    ("measurable", "Outcomes", "Course outcomes are measurable and written from the learner's view.", "measurable"),
    ("aligned", "Outcomes", "Module objectives support the course outcomes.", "aligned"),
    ("assess_aligned", "Assessment", "Every assessment measures stated outcomes.", "assess_aligned"),
    ("rubrics", "Assessment", "Grading criteria and rubrics are shared with learners before they submit.", "rubrics"),
    ("progress", "Assessment", "Learners have several chances to check their progress, at least one each week.", "progress"),
    ("materials", "Materials", "Materials support the outcomes, are current and cleared every validation gate.", "materials"),
    ("sources", "Materials", "Sources are cited and permissions are recorded.", "sources"),
    ("active", "Activities and interaction", "Activities ask learners to practice what the outcomes require.", "active"),
    ("rsi", "Activities and interaction", "The instructor's interaction plan is stated and scheduled every week.", "rsi"),
    ("tech", "Technology", "Tools support the outcomes and launch from the LMS.", None),
    ("support", "Learner support", "Learners can find technical, academic and accessibility support.", None),
    ("a11y", "Accessibility and usability", "Content meets WCAG 2.1 AA and works with assistive technology.", "a11y"),
    ("workload", "Workload", "Workload is within the credit-hour range for the credits awarded.", "workload"),
]


def _auto(P: Program, key: str):
    if key == "intro":
        ip = interaction(P)
        return bool(ip["rows"]) and "discuss" in ip["rows"][0]["types"]
    if key == "measurable":
        return c_measurable(P)[0]
    if key in ("aligned", "assess_aligned"):
        if P.profile["design_templates"]["sequence"] == "mastery":
            from .cbe import cbe_alignment

            return cbe_alignment(P)["ok"]
        al = alignment(P)
        return not al["gaps"] if key == "aligned" else not al["orphans"]
    if key == "rubrics":
        return all((a.get("rubric_rows") or 0) > 0 or a.get("auto_grade") == "score" for a in P.assessments) and bool(P.assessments)
    if key == "progress":
        return bool(P.courses) and all(any(a.get("course_id") == c["course_id"] for a in P.assessments) for c in P.courses)
    if key in ("materials", "a11y"):
        return bool(P.assets) and all(a.get("state") == "validated" for a in P.assets)
    if key == "sources":
        return bool(P.assets) and all(a.get("provenance") for a in P.assets)
    if key == "active":
        seat = (P.bp or {}).get("seat_time", {}).get("rows", [])
        return bool(seat) and all(float(r.get("practice", 0)) > 0 for r in seat)
    if key == "rsi":
        return interaction(P)["ok"]
    if key == "workload":
        return r_workload(P)[0] is not False
    return None


@memo
def quality_review(P: Program) -> dict:
    sv = saved(P.s, P.pid, "quality_review") or {}
    marks = sv.get("marks", {})
    custom = sv.get("standards")
    items = [(f"u{i}", sv.get("standards_name", "Client standards"), t, None) for i, t in enumerate(custom, 1)] if custom else REVIEW
    rows = []
    for key, area, text, auto in items:
        a = _auto(P, auto) if auto else None
        m = marks.get(key)
        status = m["status"] if m else ("met" if a else ("not met" if a is False else "to review"))
        rows.append({"key": key, "area": area, "text": text, "auto": a, "mark": m, "status": status})
    met = sum(1 for r in rows if r["status"] == "met")
    return {"rows": rows, "met": met, "total": len(rows), "complete": met == len(rows), "custom": bool(custom), "standards_name": sv.get("standards_name", "")}


# ---------------------------------------------------------------- instructor kit (document)
def instructor_kit(c: dict) -> list:
    from .. import methodology

    s = c["s"]
    P = Program(s, c["p"].id, methodology.for_program(s, c["p"].id))
    if not P.bp:
        return [("p", "The instructor kit fills when the Blueprint exists.")]
    oc = P.outcome_checks()
    ip = interaction(P)
    al = alignment(P) if oc else None
    objs = P.objectives
    b = [("h", "1. Facilitation guide")]
    b.append(("p", "Course outcomes: " + " | ".join(f"CO{o['n']}: {o['text']}" for o in oc) if oc else "Outcomes are the Program objectives in the Blueprint."))
    rows = []
    tmap = dict(ip["types"])
    for c2, r in zip(P.courses, ip["rows"], strict=True):
        acts = ", ".join(m["title"] for m in c2.get("modules", []))
        rows.append([c2["name"], acts, "; ".join(tmap[t] for t in r["types"])])
    b.append(("table", ["Week", "Activities", "Instructor touchpoints"], rows))
    b.append(("h", "2. Grading guide"))
    g = []
    for a in P.assessments:
        cos = [f"CO{r['o']['n']}" for r in (al["rows"] if al else []) if a in r["assessments"]]
        g.append(
            [
                a["name"],
                a["type"],
                ", ".join(cos) or "Program objectives",
                f"{a.get('rubric_rows') or 'auto-scored'}",
                "Instructor" if a.get("auto_grade") != "score" else "Auto-scored, instructor reviews",
            ]
        )
    b.append(("table", ["Assessment", "Type", "Outcomes", "Rubric rows", "Grading"], g))
    b.append(("p", f"Credit is earned at {P.pr.get('pass_mark')} percent or better within {P.pr.get('attempts')} attempts, subject to the institution's grading policy."))
    b.append(("h", "3. Announcements"))
    ann = [f"Welcome: introduce yourself, how the Course runs, how to reach you, and the first-week task ({P.courses[0]['name']})."]
    for c2 in P.courses[1:]:
        ann.append(f"{c2['name']}: what this week covers, what is due, and one tip from last week's work.")
    b.append(("ul", ann))
    b.append(("h", "4. Discussion prompts"))
    prompts = []
    for c2 in P.courses:
        ob = [objs[o]["statement"] for m in c2.get("modules", []) for o in m.get("objective_ids", []) if o in objs][:1]
        prompts.append(f"{c2['name']}: Describe a time you would need to {(ob[0][0].lower() + ob[0][1:]) if ob else 'use this week’s skills'}. What would you do first, and why?")
    b.append(("ul", prompts))
    return b


@view("develop", "kit")
def v_kit(s, pid, profile, request):
    return {"tpl": "method/kit.html"}


def round_up(x: float) -> int:
    return int(math.ceil(x))
