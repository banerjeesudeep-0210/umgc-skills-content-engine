"""Profile C depth: course competencies with mastery statements and Lightcast skills, mastery thresholds and the
retake rule, the pacing guide, diagnostics, and the equivalency record.

Course-based competency education mapped to credit hours. Not a direct assessment program; credits are awarded on
mastery, and the 42 to 45 hours per credit is recorded as expected effort for a typical learner."""

from __future__ import annotations

import math

from . import check, criterion, saved, view
from .shared import Program, memo

ORDER = {"capstone": 3, "project": 3, "lab": 2, "knowledge check": 1}


@memo
def settings(P: Program) -> dict:
    sv = saved(P.s, P.pid, "cbe") or {}
    base = dict(P.profile.get("retakes", {"max": 2, "versions": 3, "wait_hours": 24, "items_per_version": 5}))
    base.update(sv.get("retakes", {}))
    return {"threshold": int(sv.get("threshold", P.profile.get("mastery_threshold_pct", 80))), "retakes": base, "comp": sv.get("competencies", {}), "saved": sv}


@memo
def competencies(P: Program) -> list:
    st = settings(P)
    oc = P.outcome_checks()
    lo, hi = P.profile.get("hours_per_credit_min", 42), P.profile.get("hours_per_credit_max", 45)
    target = P.credits() * (lo + hi) / 2
    out = []
    for o in oc:
        sk = o["skills"] or [(None, None, None)]
        for m, (sid, name, lc) in enumerate(sk, start=1):
            cid = f"C{o['n']}.{m}"
            # the most targeted performance task that measures the skill (the competency's own assignment, not the capstone)
            ass = sorted(
                [a for a in P.assessments if sid and sid in a.get("measured", [])],
                key=lambda a: (not a.get("performance_task"), len(a.get("measured", [])), -ORDER.get(a.get("type"), 0)),
            )
            mods = [x for x in P.modules if sid and sid in x.get("skill_ids", [])]
            row = {
                "id": cid,
                "outcome": o,
                "skill_id": sid,
                "skill": name or "",
                "lightcast_id": lc or "",
                "statement": f"{o['text'].rstrip('.')}" + (f": {name}" if name and len(sk) > 1 else ""),
                "assessment": ass[0] if ass else None,
                "resources": mods,
                "weight": max(1, len(mods)),
            }
            row.update({k: v for k, v in st["comp"].get(cid, {}).items() if k in ("statement", "threshold")})
            row["threshold"] = int(row.get("threshold") or st["threshold"])
            row["mastery"] = f"Demonstrates {name or 'the outcome'} at or above {row['threshold']} percent on the mastery assessment"
            out.append(row)
    w = sum(r["weight"] for r in out) or 1
    for r in out:
        r["hours"] = round(target * r["weight"] / w, 1)
    return out


@view("skills", "cbe")
def v_cbe(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/cbe.html", "comps": competencies(P), "st": settings(P), "has_outcomes": bool(P.credit.get("course_outcomes"))}


@check("competency_mastery")
def c_comp(P):
    cs = competencies(P)
    bad = [c for c in cs if not c["skill_id"]]
    return (
        bool(cs) and not bad,
        (f"{len(cs)} competencies, each with a mastery statement and a Lightcast skill" if not bad else f"{len(bad)} competencies without a Lightcast skill"),
        "skills?tab=cbe",
    )


# ---------------------------------------------------------------- mastery and retakes
def planned_items(P: Program, sid: str) -> int:
    """Item bank size the Blueprint plans for a skill (the build carries a sample; the full bank is generated in production)."""
    n = 0
    for a in P.assessments:
        if a.get("type") == "knowledge check" and sid in a.get("measured", []):
            n += int((a.get("items_count") or 0) / max(1, len(a.get("measured", []))))
    return n


@memo
def mastery(P: Program) -> dict:
    st = settings(P)
    rows = []
    per = st["retakes"]["items_per_version"]
    for c in competencies(P):
        built = P.items_for({c["skill_id"]}) if c["skill_id"] else []
        planned = planned_items(P, c["skill_id"]) if c["skill_id"] else 0
        items = [None] * max(planned, len(built))
        versions = len(items) // per if per else 0
        perf = bool(c["assessment"] and c["assessment"].get("performance_task"))
        rows.append(
            dict(
                c,
                bank=len(items),
                built=len(built),
                versions=versions,
                perf=perf,
                versions_ok=perf or versions >= st["retakes"]["versions"],
                has_assessment=bool(c["assessment"]),
            )
        )
    return {
        "rows": rows,
        "st": st,
        "ok_assess": bool(rows) and all(r["has_assessment"] for r in rows),
        "ok_versions": bool(rows) and all(r["versions_ok"] for r in rows),
    }


@view("design", "mastery")
def v_mastery(s, pid, profile, request):
    P = Program(s, pid, profile)
    if not P.bp:
        return {"tpl": "method/empty.html", "what": "the Blueprint"}
    return {"tpl": "method/mastery.html", "ms": mastery(P)}


@check("mastery_assessment")
def c_mastery(P):
    m = mastery(P)
    n = sum(1 for r in m["rows"] if r["has_assessment"])
    return m["ok_assess"], f"{n} of {len(m['rows'])} competencies have a mastery assessment at {m['st']['threshold']} percent", "design?tab=mastery"


@criterion("cbe_mastery")
def r_mastery(P):
    return c_mastery(P)


@check("retake_versions")
def c_retakes(P):
    m = mastery(P)
    n = sum(1 for r in m["rows"] if r["versions_ok"])
    return m["ok_versions"], f"{n} of {len(m['rows'])} competencies have {m['st']['retakes']['versions']} retake versions (or a performance task)", "design?tab=mastery"


@criterion("cbe_retakes")
def r_retakes(P):
    return c_retakes(P)


# ---------------------------------------------------------------- pacing guide
@memo
def pacing(P: Program) -> dict:
    cs = competencies(P)
    total = round(sum(c["hours"] for c in cs), 1)
    wh = float(P.pr.get("weekly_hours") or 10)
    rec = max(1, int(total / wh + 0.5)) if total else P.weeks()
    lo, hi = P.profile.get("hours_per_credit_min", 42), P.profile.get("hours_per_credit_max", 45)
    cr = P.credits()
    rows, cum = [], 0.0
    for c in cs:
        cum += c["hours"]
        rows.append(dict(c, week=max(1, math.ceil(cum / wh)), cum=round(cum, 1)))
    marker = math.ceil(rec * 1.5)
    return {
        "rows": rows,
        "total": total,
        "weekly_hours": wh,
        "recommended_weeks": rec,
        "minimum_pace": round(len(cs) / marker, 2) if cs else 0,
        "marker_weeks": marker,
        "tmin": round(lo * cr, 1),
        "tmax": round(hi * cr, 1),
        "credits": cr,
        "ok": cr > 0 and lo * cr <= total <= hi * cr,
        "equivalency": __import__("engine.method.credit", fromlist=["equivalency_record"]).equivalency_record(P, total),
    }


# ---------------------------------------------------------------- diagnostics
@memo
def diagnostics(P: Program) -> list:
    st = settings(P)
    out = []
    for c in competencies(P):
        built = len(P.items_for({c["skill_id"]})) if c["skill_id"] else 0
        pool = max(built, planned_items(P, c["skill_id"]) if c["skill_id"] else 0)
        out.append(
            {
                "c": c,
                "pool": pool,
                "built": built,
                "diag": min(5, pool),
                "ok": pool >= 3,
                "rule": f"Score {c['threshold']} percent or higher to go straight to the mastery assessment",
                "st": st,
            }
        )
    return out


@view("develop", "diagnostics")
def v_diag(s, pid, profile, request):
    P = Program(s, pid, profile)
    if not P.bp:
        return {"tpl": "method/empty.html", "what": "the Blueprint"}
    return {"tpl": "method/diagnostics.html", "rows": diagnostics(P)}


# ---------------------------------------------------------------- equivalency record
@view("design", "equivalency")
def v_equiv(s, pid, profile, request):
    P = Program(s, pid, profile)
    if not P.bp:
        return {"tpl": "method/empty.html", "what": "the Blueprint"}
    return {"tpl": "method/equivalency.html", "pg": pacing(P), "policy": profile.get("credit_hour_policy", {})}


@criterion("cbe_equivalency")
def r_equiv(P):
    pg = pacing(P)
    eq = pg["equivalency"]
    if pg["ok"] and eq["current"]:
        return True, f"{pg['total']} hours expected effort for {pg['credits']:g} credits; approved by {eq['rec']['by']}", "design?tab=equivalency"
    return (
        (None if pg["ok"] else False),
        f"{pg['total']} hours expected effort (range {pg['tmin']} to {pg['tmax']}); " + ("record not yet approved" if pg["ok"] else "outside the range"),
        "design?tab=equivalency",
    )


# ---------------------------------------------------------------- alignment for competency-based courses
@memo
def cbe_alignment(P: Program) -> dict:
    cs = competencies(P)
    gaps = [c for c in cs if not c["assessment"]]
    used = {c["assessment"]["assessment_id"] for c in cs if c["assessment"]}
    orphans = [a for a in P.assessments if a["assessment_id"] not in used and not (set(a.get("measured", [])) & {c["skill_id"] for c in cs})]
    ok = bool(cs) and not gaps and not orphans
    return {
        "rows": cs,
        "gaps": gaps,
        "orphans": orphans,
        "ok": ok,
        "summary": "Every competency has a mastery assessment and every assessment serves a competency"
        if ok
        else f"{len(gaps)} competencies without a mastery assessment; {len(orphans)} assessments without a competency",
    }
