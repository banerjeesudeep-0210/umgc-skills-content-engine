"""The bridge between tracks: noncredit competencies matched to credit course outcomes (term-based) or credit
competencies (competency-based) through shared Lightcast skill IDs.

Exact Lightcast ID matches count in full; a credit skill with no exact match but the same Lightcast subcategory as
the competency counts half. The studio suggests the best pairing; a named person confirms or rejects it. Confirmed
pairings produce the articulation packet that goes into the credit-evaluation packet."""

from __future__ import annotations

import math

from sqlalchemy import select

from .. import methodology
from ..db import Program as Prog
from ..db import get_record, list_records, log, put_record
from . import stamp, view
from .shared import BLOOM_ORDER, Program, band, rank

THRESHOLD = 50
HOURS_PER_CREDIT = 45


def _P(s, pid):
    return Program(s, pid, methodology.for_program(s, pid))


def is_noncredit(profile: dict) -> bool:
    return profile.get("entry_anchor") == "occupation"


def noncredit_units(P: Program) -> list:
    from .noncredit import clock_hours

    ch = {r["course_id"]: r["total"] for r in clock_hours(P)["rows"]} if P.bp else {}
    taught = {}
    for m in P.modules:
        for sid in m.get("skill_ids", []):
            taught.setdefault(m["course_id"], []).append(sid)
    out = []
    for c in (P.sm or {}).get("competencies", []):
        sk = [P.skills[x] for x in c.get("skill_ids", []) if x in P.skills]
        ids = {k["skill_id"] for k in sk}
        hours = 0.0
        for cid, lst in taught.items():
            if lst:
                hours += ch.get(cid, 0) * sum(1 for x in lst if x in ids) / len(lst)
        out.append(
            {
                "id": c["competency_id"],
                "name": c["name"],
                "lc": {k["lightcast_skill_id"] for k in sk if k.get("lightcast_skill_id")},
                "names": {k["lightcast_skill_id"]: k.get("lightcast_skill_name") or k["name"] for k in sk if k.get("lightcast_skill_id")},
                "sub": {k.get("subcategory") for k in sk if k.get("subcategory")},
                "band": max([band(k.get("exit_level")) for k in sk] or [3]),
                "level": c.get("exit_level", ""),
                "assessments": [a["name"] for a in P.assessments if ids & set(a.get("measured", []))],
                "hours": round(hours, 1),
            }
        )
    return out


def credit_units(P: Program) -> list:
    subs = {k.get("lightcast_skill_id"): k.get("subcategory") for k in P.skills.values()}
    if P.profile["design_templates"]["sequence"] == "mastery":
        from .cbe import competencies

        out = []
        for c in competencies(P):
            lc = {c["lightcast_id"]} if c["lightcast_id"] else set()
            out.append(
                {
                    "id": c["id"],
                    "name": c["statement"],
                    "lc": lc,
                    "names": {c["lightcast_id"]: c["skill"]} if lc else {},
                    "subs": {x: subs.get(x) for x in lc},
                    "bloom": c["outcome"]["bloom"],
                    "assessments": [c["assessment"]["name"]] if c["assessment"] else [],
                }
            )
        return out
    out = []
    for o in P.outcome_checks():
        lc = {x[2] for x in o["skills"] if x[2]}
        out.append(
            {
                "id": f"CO{o['n']}",
                "name": o["text"],
                "lc": lc,
                "names": {x[2]: x[1] for x in o["skills"] if x[2]},
                "subs": {x: subs.get(x) for x in lc},
                "bloom": o["bloom"],
                "assessments": [a["name"] for a in P.assessments if {x[0] for x in o["skills"]} & set(a.get("measured", []))],
            }
        )
    return out


def score(nc: dict, cu: dict) -> dict:
    exact = nc["lc"] & cu["lc"]
    partial = {x for x in cu["lc"] - nc["lc"] if cu["subs"].get(x) and cu["subs"][x] in nc["sub"]}
    pct = round(100 * (len(exact) + 0.5 * len(partial)) / max(1, len(cu["lc"])))
    lvl = "Match" if nc["band"] >= rank(cu["bloom"]) or cu["bloom"] not in BLOOM_ORDER else "Below"
    return {"pct": pct, "exact": sorted(cu["names"].get(x, x) for x in exact), "partial": sorted(cu["names"].get(x, x) for x in partial), "level": lvl}


def pair_ids(s, pid: int) -> tuple:
    """(noncredit pid, credit pid) for a Program's pairing, or None."""
    for r in list_records(s, pid, "crosswalk"):
        if "pair_of" in r.data:
            return (r.data["pair_of"], pid)
        return (pid, int(r.key))
    return None


def paired_ids(s, pid: int) -> set:
    p = pair_ids(s, pid)
    return {x for x in (p or ()) if x != pid}


def candidates(s, pid: int, profile: dict) -> list:
    want = not is_noncredit(profile)
    out = []
    for p in s.execute(select(Prog).order_by(Prog.id)).scalars():
        if p.id == pid or (p.brief or {}).get("archived"):
            continue
        prof = methodology.definition(s, p)
        if is_noncredit(prof) == want:
            out.append({"id": p.id, "name": p.name, "profile": prof["short"]})
    return out


def match(s, nc_pid: int, cr_pid: int) -> dict:
    N, C = _P(s, nc_pid), _P(s, cr_pid)
    rec = get_record(s, nc_pid, "crosswalk", str(cr_pid))
    pairs = (rec.data if rec else {}).get("pairs", {})
    ncu = noncredit_units(N)
    by_id = {u["id"]: u for u in ncu}
    rows = []
    for cu in credit_units(C):
        scored = sorted(({"nc": u, **score(u, cu)} for u in ncu), key=lambda x: (-x["pct"], -len(x["exact"])))
        best = scored[0] if scored and scored[0]["pct"] > 0 else None
        p = pairs.get(cu["id"])
        chosen = by_id.get(p["competency_id"]) if p and p.get("competency_id") in by_id else (best["nc"] if best else None)
        sc = score(chosen, cu) if chosen else None
        rows.append(
            {
                "cu": cu,
                "best": best,
                "alts": [x for x in scored[1:4] if x["pct"] > 0],
                "chosen": chosen,
                "sc": sc,
                "suggested": bool(best and best["pct"] >= THRESHOLD),
                "decision": p,
                "status": (p or {}).get("status") or ("suggested" if best and best["pct"] >= THRESHOLD else "no match"),
            }
        )
    confirmed = [r for r in rows if r["status"] == "confirmed"]
    return {"nc": N, "cr": C, "rows": rows, "confirmed": confirmed, "coverage": round(100 * len(confirmed) / max(1, len(rows))), "units": ncu}


def articulation(s, nc_pid: int, cr_pid: int) -> dict:
    m = match(s, nc_pid, cr_pid)
    N, C = m["nc"], m["cr"]
    from .noncredit import clock_hours

    total = clock_hours(N)["total"] if N.bp else 0
    rows, used = [], set()
    for r in m["confirmed"]:
        u = r["chosen"]
        rows.append(
            {
                "competency": f"{u['id']} {u['name']}",
                "outcome": f"{r['cu']['id']} {r['cu']['name']}",
                "overlap": r["sc"]["pct"],
                "level": r["sc"]["level"],
                "evidence_nc": ", ".join(u["assessments"]) or "none",
                "evidence_cr": ", ".join(r["cu"]["assessments"]) or "none",
                "hours": u["hours"] if u["id"] not in used else 0,
                "credits": round(u["hours"] / HOURS_PER_CREDIT, 2) if u["id"] not in used else 0,
                "by": (r["decision"] or {}).get("by", ""),
            }
        )
        used.add(u["id"])
    course_credits = C.credits()
    all_credits = int(total // HOURS_PER_CREDIT)
    toward = min(int(course_credits), all_credits) if m["coverage"] >= 70 else 0
    code = C.credit.get("course_code") or C.s.get(Prog, cr_pid).name
    return {
        "rows": rows,
        "total_hours": total,
        "mapped_hours": round(sum(r["hours"] for r in rows), 1),
        "coverage": m["coverage"],
        "toward": toward,
        "elective": max(0, all_credits - toward) if toward else 0,
        "all_credits": all_credits,
        "course_code": code,
        "course_credits": course_credits,
        "line": (
            f"Recommended {toward} credit{'s' if toward != 1 else ''} toward {code}"
            + (f" plus {all_credits - toward} elective credit(s)" if all_credits - toward > 0 and toward else "")
            + f": {m['coverage']} percent of {code} outcomes matched and confirmed, {total} clock hours."
            if toward
            else f"Not yet recommended: {m['coverage']} percent of {code} outcomes confirmed (70 percent needed)."
        ),
    }


def status_for(s, pid: int) -> dict:
    p = pair_ids(s, pid)
    if not p:
        return {"state": "none", "line": "No Crosswalk to a credit course yet", "credits_mapped": 0}
    a = articulation(s, *p)
    state = "confirmed" if a["rows"] else "suggested"
    return {"state": state, "line": a["line"] if a["rows"] else f"Paired with {a['course_code']}; pairings suggested, none confirmed yet", "credits_mapped": a["toward"]}


def set_pair(s, pid: int, other: int, by: str) -> tuple:
    me = methodology.for_program(s, pid)
    nc, cr = (pid, other) if is_noncredit(me) else (other, pid)
    for r in list_records(s, nc, "crosswalk") + list_records(s, cr, "crosswalk"):
        s.delete(r)
    s.flush()
    put_record(s, nc, "crosswalk", str(cr), {"pairs": {}, "created": stamp(by)})
    put_record(s, cr, "crosswalk", str(nc), {"pair_of": nc})
    log(s, nc, by, "trace", f"Crosswalk started with Program {cr}.")
    log(s, cr, by, "trace", f"Crosswalk started with Program {nc}.")
    return nc, cr


def decide(s, nc: int, cr: int, unit: str, competency: str, status: str, by: str, role: str) -> None:
    rec = get_record(s, nc, "crosswalk", str(cr))
    d = dict(rec.data)
    pairs = dict(d.get("pairs", {}))
    pairs[unit] = {"competency_id": competency, "status": status, **stamp(by, role)}
    d["pairs"] = pairs
    put_record(s, nc, "crosswalk", str(cr), d, bump=True)
    log(s, nc, by, "trace", f"Crosswalk {unit} to {competency}: {status} by {by}.")
    log(s, cr, by, "trace", f"Crosswalk {unit} to {competency}: {status} by {by}.")


def reuse_suggestions(m: dict) -> list:
    """Modules that teach the same Lightcast skills on both sides: offered for reuse in the other track."""
    out = []
    N, C = m["nc"], m["cr"]
    lc_of = lambda P, m2: {P.skills[x].get("lightcast_skill_id") for x in m2.get("skill_ids", []) if x in P.skills}
    for r in m["rows"]:
        if r["status"] not in ("confirmed", "suggested") or not r["chosen"]:
            continue
        shared = r["chosen"]["lc"] & r["cu"]["lc"]
        if not shared:
            continue
        nm = [x for x in N.modules if lc_of(N, x) & shared]
        cm = [x for x in C.modules if lc_of(C, x) & shared]
        out.append({"unit": r["cu"]["id"], "nc_modules": nm[:3], "cr_modules": cm[:3], "skills": sorted(r["cu"]["names"].get(x, x) for x in shared)})
    return out


@view("trace", "crosswalk")
def v_crosswalk(s, pid, profile, request):
    p = pair_ids(s, pid)
    ctx = {
        "tpl": "method/crosswalk.html",
        "pair": p,
        "cands": candidates(s, pid, profile),
        "noncredit": is_noncredit(profile),
        "other_label": "credit course" if is_noncredit(profile) else "noncredit Program",
    }
    b = s.get(Prog, pid).brief or {}
    ctx["is_sample"] = bool(b.get("sample"))
    if p:
        m = match(s, *p)
        ctx.update(m=m, art=articulation(s, *p), reuse=reuse_suggestions(m), names={x: s.get(Prog, x).name for x in p}, threshold=THRESHOLD)
    return ctx


def credits_line(hours: float) -> str:
    return f"{math.floor(hours / HOURS_PER_CREDIT)} credits at {HOURS_PER_CREDIT} hours each"
