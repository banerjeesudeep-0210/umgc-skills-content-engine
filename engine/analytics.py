"""Insights analytics, computed once per measurement from xAPI statements and stored on the metrics record.

Everything here is derived, never typed: week-by-week results, the path to completion, per-Course drill-downs,
learning-path health with content-issue signals and a confidence level, the learner roster and each learner's
knowledge graph. Demographics are never an input to any learner flag.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict

from sqlalchemy import select

from . import config
from .db import Statement, get_record, list_records, put_record

PASS = 0.7  # knowledge check pass score
MASTERY_MIN_ITEMS = 3  # a skill state is shown only with at least this many answered items
ANALYTICS_VERSION = 6


def _skill_state(correct: int, total: int) -> str:
    if total == 0:
        return "not started"
    if total < MASTERY_MIN_ITEMS:
        return "too little evidence"
    r = correct / total
    return "mastered" if r >= 0.8 else ("developing" if r >= 0.5 else "not yet")


def compute(s, pid: int, release: str, metrics: dict) -> dict:
    bp = get_record(s, pid, "blueprint").data
    smr = get_record(s, pid, "skills_map")
    skills = {k["skill_id"]: k for k in (smr.data["skills"] if smr else [])}
    st = list(s.execute(select(Statement).where(Statement.program_id == pid)).scalars())
    assets = {r.key: r.data for r in list_records(s, pid, "asset")}
    courses = bp["courses"]
    order = [m["module_id"] for c in courses for m in c["modules"]]
    kc_of = {a["course_id"]: a for a in bp["assessments"] if a["type"] == "knowledge check"}
    kc_asset = {f"A-{a['assessment_id']}": a for a in bp["assessments"]}

    learners = sorted({x.learner for x in st if not x.learner.startswith("preview:")})
    n = len(learners)
    L = {
        k: {
            "launched": set(),
            "completed": set(),
            "dropped": None,
            "scores": {},
            "items": defaultdict(lambda: [0, 0]),
            "asked": Counter(),
            "program_min": None,
            "minutes": 0.0,
            "summative": None,
            "capstone": False,
        }
        for k in learners
    }
    exp_total = None
    for x in st:
        d = L.get(x.learner)
        if d is None:
            continue
        oid = x.object_id or ""
        if x.verb == "launched" and oid.startswith("M-"):
            d["launched"].add(oid[2:])
        elif x.verb == "completed" and oid.startswith("M-"):
            d["completed"].add(oid[2:])
            d["minutes"] += x.duration_min or 0
        elif x.verb == "dropped" and oid.startswith("M-"):
            d["dropped"] = oid[2:]
        elif x.verb == "completed" and oid == "PROGRAM":
            d["program_min"] = x.duration_min
            exp_total = (x.extra or {}).get("expected_min", exp_total)
        elif x.verb == "scored" and oid == "SUMMATIVE":
            d["summative"] = max(d["summative"] or 0, x.result_score or 0)
        elif x.verb == "submitted" and oid == "CAPSTONE":
            d["capstone"] = True
        elif x.verb == "scored" and oid in kc_asset:
            d["scores"][kc_asset[oid]["course_id"]] = x.result_score or 0
        elif x.verb == "answered":
            sk = (x.extra or {}).get("skill_id")
            if sk:
                d["items"][sk][1] += 1
                d["items"][sk][0] += 1 if x.result_success else 0
        elif x.verb == "asked" and oid.startswith("M-"):
            d["asked"][oid[2:]] += 1
    exp_total = exp_total or 1

    # ---- week by week (one Course per week by default)
    weeks = []
    for i, c in enumerate(courses):
        cid = c["course_id"]
        passed = sum(1 for d in L.values() if d["scores"].get(cid, -1) >= PASS)
        failed = sum(1 for d in L.values() if 0 <= d["scores"].get(cid, -1) < PASS)
        if cid not in kc_of or passed + failed == 0:  # no knowledge check data: finishing the Course counts
            mods = {m["module_id"] for m in c["modules"]}
            passed = sum(1 for d in L.values() if mods <= d["completed"])
            failed = 0
        sc = [d["scores"][cid] for d in L.values() if cid in d["scores"]]
        weeks.append(
            {
                "week": i + 1,
                "course_id": cid,
                "name": c["name"],
                "passed": passed,
                "failed": failed,
                "not_attempted": max(0, n - passed - failed),
                "pass_pct": round(100 * passed / n, 1) if n else 0,
                "avg_score": round(100 * statistics.mean(sc)) if sc else None,
            }
        )
    spike = max(weeks, key=lambda w: w["failed"], default=None)

    # ---- path to completion
    first = courses[0]["modules"][0]["module_id"] if courses and courses[0]["modules"] else None
    mid = courses[max(0, len(courses) // 2 - 1)] if courses else None
    within150 = sum(1 for d in L.values() if d["program_min"] is not None and d["program_min"] <= 1.5 * exp_total)
    n_mods = sum(len(c["modules"]) for c in courses) or 1
    funnel = [
        ("Enrolled", n),
        ("Started Course 1", sum(1 for d in L.values() if first in d["launched"])),
        (
            f"Finished Course {courses.index(mid) + 1}" if mid else "Finished the midpoint",
            sum(1 for d in L.values() if mid and {m["module_id"] for m in mid["modules"]} <= d["completed"]),
        ),
        ("Finished every Module", sum(1 for d in L.values() if len(d["completed"]) >= n_mods)),
        ("Passed the summative (80 percent)", sum(1 for d in L.values() if (d["summative"] or 0) >= 0.8)),
        ("Completed (capstone submitted)", sum(1 for d in L.values() if d["program_min"] is not None)),
        ("Completed within 150 percent", within150),
    ]
    funnel = [{"label": a, "n": b, "pct": round(100 * b / n, 1) if n else 0} for a, b in funnel]

    # ---- ability proxy: mean knowledge check score of what the learner attempted
    ability = {k: (statistics.mean(d["scores"].values()) if d["scores"] else 0.0) for k, d in L.items()}
    med_ab = statistics.median(ability.values()) if ability else 0
    top = {k for k, v in ability.items() if v >= med_ab}

    # ---- module signals
    mrows = {m["module_id"]: m for m in metrics.get("modules", [])}
    asked_by_mod = Counter()
    for d in L.values():
        asked_by_mod.update(d["asked"])
    med_asked = statistics.median(asked_by_mod.values()) if asked_by_mod else 0
    items = metrics.get("items", [])
    weak_items = [i for i in items if i.get("discrimination") is not None and i["discrimination"] < 0.2 and i["p_value"] < 0.65]
    weak_by_kc = defaultdict(list)
    for i in weak_items:
        weak_by_kc[i["assessment"]].append(i)
    th = config.THRESHOLDS
    nodes = []
    for c in courses:
        for m in c["modules"]:
            mid_ = m["module_id"]
            r = mrows.get(mid_, {})
            sig = []
            if r.get("dropoff_pct", 0) > th["module_dropoff_pct"]:
                sig.append(f"Drop-off {r['dropoff_pct']}% (threshold {th['module_dropoff_pct']}%)")
            if r.get("time_ratio") and r["time_ratio"] > th["time_on_task_ratio_high"]:
                sig.append(f"Time {r['time_ratio']} times design")
            if med_asked and asked_by_mod[mid_] >= max(4, 2.5 * med_asked):
                sig.append(f"{asked_by_mod[mid_]} tutor questions (typical {int(med_asked)})")
            chk = (assets.get(f"M-{mid_}", {}) or {}).get("checks") or {}
            nev = (chk.get("skills_trace") or {}).get("declared_not_evidenced") or []
            if nev:
                sig.append("Lightcast does not find " + ", ".join(skills.get(x, {}).get("name", x) for x in nev[:2]) + " in the text")
            # localized: the stop-outs concentrate here rather than across the Program
            others = [x.get("dropoff_pct", 0) for k2, x in mrows.items() if k2 != mid_]
            avg_other = round(sum(others) / len(others), 1) if others else 0
            if r.get("dropoff_pct", 0) > th["module_dropoff_pct"] and r["dropoff_pct"] >= 3 * max(avg_other, 1):
                sig.append(f"Confined to this Module (others average {avg_other}%)")
            strong = len(sig)
            health = "issue" if strong >= 2 else ("watch" if strong == 1 else "ok")
            conf = "High" if strong >= 3 else ("Medium" if strong == 2 else ("Low" if strong == 1 else ""))
            nodes.append(
                {
                    "id": mid_,
                    "kind": "module",
                    "course_id": c["course_id"],
                    "title": m["title"],
                    "health": health,
                    "confidence": conf,
                    "signals": sig,
                    "skills": m.get("skill_ids", []),
                    "dropoff_pct": r.get("dropoff_pct", 0),
                    "time_ratio": r.get("time_ratio"),
                    "asked": asked_by_mod[mid_],
                    "reached": r.get("launched", 0),
                    "completed": r.get("completed", 0),
                }
            )
        a = kc_of.get(c["course_id"])
        if a:
            kc = a["assessment_id"]
            att = [k for k, d in L.items() if c["course_id"] in d["scores"]]
            fails = [k for k in att if L[k]["scores"][c["course_id"]] < PASS]
            top_att = [k for k in att if k in top]
            top_pass = round(100 * sum(1 for k in top_att if L[k]["scores"][c["course_id"]] >= PASS) / len(top_att), 1) if top_att else 0
            sig, health, conf = [], "ok", ""
            for wi in weak_by_kc.get(kc, []):
                sig.append(f"Item {wi['item_id'].split('-')[-1]}: {round(wi['p_value'] * 100)}% correct, discrimination {wi['discrimination']}")
            if sig:
                health, conf = "issue", "High" if min(w["discrimination"] for w in weak_by_kc[kc]) < th["item_discrimination_min"] + 0.02 else "Medium"
                sig.append("Strong and weak learners miss it alike: the answer key or wording is the likely cause")
            elif fails and top_pass >= 90 and sum(1 for k in fails if k not in top) / len(fails) >= 0.75:
                health, conf = "learner", "Learner-driven"
                sig.append(f"{sum(1 for k in fails if k not in top)} of {len(fails)} failures are learners already behind; top half passes at {top_pass}%")
            nodes.append(
                {
                    "id": kc,
                    "kind": "assessment",
                    "course_id": c["course_id"],
                    "title": a["name"],
                    "health": health,
                    "confidence": conf,
                    "signals": sig,
                    "skills": a.get("measured", []),
                    "attempted": len(att),
                    "failed": len(fails),
                    "top_half_pass_pct": top_pass,
                }
            )
    flagged = [x for x in nodes if x["health"] in ("issue", "watch", "learner")]
    flagged.sort(key=lambda x: {"issue": 0, "watch": 1, "learner": 2}[x["health"]] * 10 + {"High": 0, "Medium": 1, "Low": 2}.get(x["confidence"], 3))
    active = []
    for c in courses:
        mods = {m["module_id"] for m in c["modules"]}
        active.append(sum(1 for d in L.values() if d["dropped"] is None or (d["dropped"] not in mods and order.index(d["dropped"]) > order.index(c["modules"][-1]["module_id"]))))

    # ---- per Course drill-down
    by_course = {}
    for c in courses:
        cid = c["course_id"]
        mods = [x for x in nodes if x["kind"] == "module" and x["course_id"] == cid]
        kc = kc_of.get(cid)
        its = [i for i in items if kc and i["assessment"] == kc["assessment_id"]]
        item_skill = {}
        for a in assets.values():
            if a.get("asset_type") == "assessment" and kc and a.get("ref_id") == kc["assessment_id"]:
                for it in (a["revisions"].get(str(a["revision"]), {}) or {}).get("items", []):
                    item_skill[it["item_id"]] = it.get("skill_id")
        cs = sorted({sk for m in c["modules"] for sk in m.get("skill_ids", [])})
        mastery = []
        for sk in cs:
            states = Counter(_skill_state(*L[k]["items"][sk]) for k in learners if L[k]["items"][sk][1])
            tot = sum(v for s_, v in states.items() if s_ != "too little evidence")
            thin = states.get("too little evidence", 0)
            mastery.append({"skill_id": sk, "name": skills.get(sk, {}).get("name", sk), "mastered_pct": round(100 * states["mastered"] / tot, 1) if tot else None, "evidence": tot, "thin": thin})
        lost = sum(1 for d in L.values() if d["dropped"] in {m["module_id"] for m in c["modules"]})
        w = next(x for x in weeks if x["course_id"] == cid)
        by_course[cid] = {
            "course_id": cid,
            "name": c["name"],
            "modules": mods,
            "questions": [dict(i, skill_id=item_skill.get(i["item_id"])) for i in its],
            "mastery": mastery,
            "lost": lost,
            "kc": kc["assessment_id"] if kc else None,
            "kc_pass_pct": round(100 * w["passed"] / max(1, w["passed"] + w["failed"]), 1),
        }

    # ---- learners roster and knowledge graph inputs
    roster = []
    for k in learners:
        d = L[k]
        fails = sum(1 for v in d["scores"].values() if v < PASS)
        if d["program_min"] is not None:
            status = "Completed" if d["program_min"] <= 1.5 * exp_total else "Completed late"
        elif d["summative"] is not None and d["summative"] < 0.8:
            status = "Summative not passed"
        elif d["summative"] is not None and not d["capstone"]:
            status = "Capstone not submitted"
        else:
            status = "Stopped"
        flags = []
        if d["dropped"]:
            flags.append(f"Stopped at Module {d['dropped']}")
        if fails >= 2:
            flags.append(f"Below the pass mark on {fails} knowledge checks")
        if d["summative"] is not None and d["summative"] < 0.8:
            flags.append(f"Summative best {round(100 * d['summative'])}% after 3 attempts (pass mark 80%)")
        if d["program_min"] is not None and d["program_min"] > 1.5 * exp_total:
            flags.append("Finished after the 150 percent window")
        progress = round(100 * len(d["completed"]) / max(1, len(order)))
        roster.append(
            {
                "learner": k,
                "status": status,
                "progress": progress,
                "avg_score": round(100 * ability[k]) if d["scores"] else None,
                "summative": round(100 * d["summative"]) if d["summative"] is not None else None,
                "flags": flags,
                "hours": round(d["minutes"] / 60, 1),
                "asked": sum(d["asked"].values()),
                "dropped": d["dropped"],
            }
        )
    return {
        "version": ANALYTICS_VERSION,
        "release": release,
        "learners": n,
        "expected_min": exp_total,
        "weeks": weeks,
        "spike_week": spike["week"] if spike and spike["failed"] else None,
        "funnel": funnel,
        "nodes": nodes,
        "flagged": flagged,
        "active_by_week": active,
        "by_course": by_course,
        "roster": roster,
        "summary": {
            "within_100_pct": metrics.get("completion", {}).get("within_100_pct"),
            "within_150_pct": metrics.get("completion", {}).get("within_150_pct"),
            "target": metrics.get("completion", {}).get("target_150_pct"),
            "issues": sum(1 for x in flagged if x["health"] == "issue"),
        },
    }


def learner_graph(s, pid: int, learner: str) -> dict:
    """One learner's knowledge graph: skill states by competency, prerequisites, and the weakest prerequisite."""
    bp = get_record(s, pid, "blueprint").data
    sm = get_record(s, pid, "skills_map").data
    st = list(s.execute(select(Statement).where(Statement.program_id == pid, Statement.learner == learner)).scalars())
    items = defaultdict(lambda: [0, 0])
    scores, completed, asked = {}, set(), Counter()
    kc_asset = {f"A-{a['assessment_id']}": a for a in bp["assessments"]}
    summative_pass = any(x.verb == "scored" and x.object_id == "SUMMATIVE" and (x.result_score or 0) >= 0.8 for x in st)
    for x in st:
        if x.verb == "answered" and (x.extra or {}).get("skill_id"):
            sk = x.extra["skill_id"]
            items[sk][1] += 1
            items[sk][0] += 1 if x.result_success else 0
        elif x.verb == "scored" and x.object_id in kc_asset:
            scores[kc_asset[x.object_id]["course_id"]] = x.result_score or 0
        elif x.verb == "completed" and (x.object_id or "").startswith("M-"):
            completed.add(x.object_id[2:])
        elif x.verb == "asked":
            asked[(x.extra or {}).get("topic") or x.object_id] += 1
    taught_week = {}
    for i, c in enumerate(bp["courses"]):
        for m in c["modules"]:
            for sk in m.get("skill_ids", []):
                taught_week.setdefault(sk, i + 1)
    comps = []
    for cp in sm.get("competencies", []):
        nodes = []
        for sk in cp.get("skill_ids", []):
            k = next((x for x in sm["skills"] if x["skill_id"] == sk), None)
            if not k:
                continue
            c, t = items[sk]
            state = _skill_state(c, t)
            mods = [m["module_id"] for cc in bp["courses"] for m in cc["modules"] if sk in m.get("skill_ids", [])]
            basis = "knowledge check items"
            if state in ("too little evidence", "not started") and summative_pass and mods and all(m in completed for m in mods):
                state, basis = "mastered", "summative pass and every Module that teaches it"
            nodes.append(
                {
                    "skill_id": sk,
                    "name": k.get("lightcast_skill_name") or k["name"],
                    "state": state,
                    "basis": basis,
                    "correct": c,
                    "total": t,
                    "week": taught_week.get(sk),
                    "tier": k.get("tier"),
                }
            )
        comps.append({"competency_id": cp["competency_id"], "name": cp["name"], "skills": nodes})
    # prerequisites: skill-level relations if present, else teaching order inside a competency
    pre = [(r["from_id"], r["to_id"]) for r in bp.get("prerequisites", []) if r.get("relation_type") == "skill_prerequisite"]
    if not pre:
        for cp in comps:
            seq = sorted(cp["skills"], key=lambda x: (x["week"] or 99, x["skill_id"]))
            pre += [(a["skill_id"], b["skill_id"]) for a, b in zip(seq, seq[1:], strict=False)]
    state = {n["skill_id"]: n["state"] for cp in comps for n in cp["skills"]}
    blocking = Counter(a for a, b in pre if state.get(a) == "not yet")
    weakest = blocking.most_common(1)[0][0] if blocking else next((k for k, v in state.items() if v == "not yet"), None)
    order = [c["course_id"] for c in bp["courses"]]
    weekly = [{"week": i + 1, "score": round(100 * scores[c]) if c in scores else None} for i, c in enumerate(order)]
    return {
        "learner": learner,
        "competencies": comps,
        "prereqs": pre,
        "weakest": weakest,
        "weekly": weekly,
        "counts": Counter(state.values()),
        "asked": asked.most_common(5),
        "completed": len(completed),
        "modules": sum(len(c["modules"]) for c in bp["courses"]),
    }


def get(s, pid: int, release: str | None = None) -> dict | None:
    """Analytics for a release, computing and caching them on the metrics record if missing or stale."""
    from .db import Program

    rel = release or s.get(Program, pid).release_version
    if not rel:
        return None
    r = get_record(s, pid, "metrics", rel)
    if not r:
        return None
    a = (r.data or {}).get("analytics")
    if not a or a.get("version") != ANALYTICS_VERSION:
        a = compute(s, pid, rel, r.data)
        put_record(s, pid, "metrics", rel, dict(r.data, analytics=a), status=r.status)
    return a
