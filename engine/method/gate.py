"""Profile checks and release checklist, evaluated from evidence. The profile names the checks and criteria; this
module looks each one up in the registry. Results are shown in Quality and Release and snapshotted on each release.
The checklist informs the release decision and is recorded with it; a named person signs it off."""

from __future__ import annotations

from . import CHECKS, CRITERIA, criterion, load_all, saved
from .shared import Program, memo

STATUS = {True: "Pass", False: "Gap", None: "Needs evidence"}


PELL_ONLY_CRITERIA = {"pell_hours", "pell_interaction", "pell_crosswalk"}
PELL_ONLY_CHECKS = {"clock_hours", "interaction_plan"}


def _pell_sized(P: Program) -> bool:
    """A Program under the profile's clock-hour floor is not sized for Workforce Pell: the Pell-only items do not apply."""
    if "clock_hour_min" not in P.profile:
        return True
    try:
        from .pell import by_id

        return by_id(P)["A2"]["score"] >= 2
    except Exception:
        return True


@memo
def evaluate(P: Program) -> dict:
    load_all()
    sized = _pell_sized(P)
    na = []
    checks = []
    for c in P.profile.get("checks", []):
        if not sized and c["id"] in PELL_ONLY_CHECKS:
            na.append(dict(c, status="Not applicable", detail="Workforce Pell item; this Program is not sized for Workforce Pell"))
            continue
        fn = CHECKS.get(c["id"])
        ok, detail, link = fn(P) if fn else (None, "Not evaluated by the studio; recorded by a person", "")
        checks.append(dict(c, ok=ok, status=STATUS[ok], detail=detail, link=link))
    rel = []
    for c in P.profile.get("release_checklist", []):
        if not sized and c["id"] in PELL_ONLY_CRITERIA:
            na.append(dict(c, status="Not applicable", detail="Workforce Pell item; this Program is not sized for Workforce Pell"))
            continue
        fn = CRITERIA.get(c["id"])
        ok, detail, link = fn(P) if fn else (None, "Recorded by a person", "")
        rel.append(dict(c, ok=ok, status=STATUS[ok], detail=detail, link=link))
    so = saved(P.s, P.pid, "gate_signoff")
    return {
        "checks": checks,
        "release": rel,
        "passed": sum(1 for r in rel if r["ok"]),
        "total": len(rel),
        "signoff": so,
        "all_pass": all(r["ok"] for r in rel),
        "note": P.profile.get("release_note", "") if sized else "Noncredit release readiness. The Program is under 150 clock hours, so Workforce Pell items are shown as not applicable.",
        "gate": P.profile.get("release_gate", "") if sized else "Noncredit release readiness check",
        "not_applicable": na,
        "pell_sized": sized,
    }


def snapshot(s, pid: int, profile: dict) -> dict:
    g = evaluate(Program(s, pid, profile))
    return {
        "profile": f"{profile['key']} v{profile.get('_version', profile.get('version'))}",
        "gate": g["gate"],
        "passed": g["passed"],
        "total": g["total"],
        "criteria": [{"id": r["id"], "label": r["label"], "status": r["status"], "detail": r["detail"]} for r in g["release"]],
        "signoff": g["signoff"],
    }


# ---------------------------------------------------------------- Profile A criteria (from the Pell rubric)
def _pell(cid, link=None):
    def fn(P):
        from .pell import by_id

        r = by_id(P)[cid]
        return (True if r["score"] >= 2 else (None if r["score"] == 1 else False)), f"{cid}: {r['evidence']}", link or r["link"]

    return fn


for _id, _cid in [
    ("pell_hours", "A2"),
    ("pell_weeks", "A1"),
    ("pell_interaction", "A3"),
    ("pell_credential", "A5"),
    ("pell_demand", "B2"),
    ("pell_employer", "B3"),
    ("pell_crosswalk", "C2"),
]:
    CRITERIA[_id] = _pell(_cid)


@criterion("pell_not_direct")
def r_not_direct(P):
    return True, f"Progress is measured in {P.profile.get('unit_of_time', 'clock hours').lower()}; not a direct assessment program", "setup?tab=methodology"


@criterion("pell_completion")
def r_completion(P):
    ps = P.pr.get("placement_source")
    return bool(ps), ("Completion definition set; placement data source: " + ps) if ps else "Completion definition set; placement data source not recorded", "setup?tab=spec"


# ---------------------------------------------------------------- shared credit criteria
@criterion("qr_a11y")
def r_a11y(P):
    a = P.assets
    ok = bool(a) and all(x.get("state") == "validated" for x in a)
    return (
        (ok if a else None),
        (f"Accessibility gate passed on all {len(a)} assets" if ok else f"{sum(1 for x in a if x.get('state') == 'validated')} of {len(a)} assets through the accessibility gate"),
        "quality?tab=a11y",
    )


@criterion("qr_faculty")
def r_faculty(P):
    so = saved(P.s, P.pid, "gate_signoff")
    return (
        (True if so else None),
        (f"Approved by {so['by']} ({so.get('role', '')}) on {so['saved_at'][:10]}" if so else "Awaiting faculty approval by a named person"),
        "quality?tab=gate_check",
    )


@criterion("qr_interaction")
def r_interaction(P):
    from .shared import interaction

    ip = interaction(P)
    return ip["ok"], ip["summary"], "design?tab=interaction"
