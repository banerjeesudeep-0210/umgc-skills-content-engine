"""Shared spine used by every profile: Program data, Bloom levels, the interaction plan and assessment templates."""

from __future__ import annotations

from .. import outcomes as outmod
from .. import spec as specmod
from ..db import get_record, list_records
from . import check, saved, view

BLOOM_ORDER = ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
# workforce exit levels sit on the same ladder, so a performance level can be compared with a Bloom level
EXIT_BAND = {"Foundational": 2, "Awareness": 1, "Working": 3, "Proficient": 3, "Advanced": 5, "Expert": 6}
ASSESS_HOURS = {"knowledge check": 0.5, "lab": 1.5, "capstone": 3.0, "practice exam": 2.0, "project": 3.0}


def memo(fn):
    """Compute a derived view once per Program object (one request), however many checks and criteria ask for it."""
    import functools

    @functools.wraps(fn)
    def wrap(P, *a):
        key = (fn.__module__, fn.__name__, a)
        cache = P.__dict__.setdefault("_memo", {})
        if key not in cache:
            cache[key] = fn(P, *a)
        return cache[key]

    return wrap


def rank(level: str | None) -> int:
    return BLOOM_ORDER.index(level) + 1 if level in BLOOM_ORDER else 0


def band(exit_level: str | None) -> int:
    return EXIT_BAND.get(exit_level or "", 3)


class Program:
    """Everything the method views read, loaded once per request."""

    def __init__(self, s, pid: int, profile: dict):
        self.s, self.pid, self.profile = s, pid, profile
        g = lambda k: get_record(s, pid, k) or None
        self.sm = g("skills_map").data if g("skills_map") else None
        self.bp = g("blueprint").data if g("blueprint") else None
        self.spec = specmod.get_spec(s, pid)
        self.pr = self.spec["program"]
        self.credit = self.pr.get("credit") or {}
        self._assets = None

    @property
    def skills(self) -> dict:
        return {k["skill_id"]: k for k in (self.sm or {}).get("skills", [])}

    @property
    def courses(self) -> list:
        return (self.bp or {}).get("courses", [])

    @property
    def modules(self) -> list:
        return [dict(m, course_id=c["course_id"], course_name=c["name"]) for c in self.courses for m in c.get("modules", [])]

    @property
    def assessments(self) -> list:
        return (self.bp or {}).get("assessments", [])

    @property
    def objectives(self) -> dict:
        return {o["objective_id"]: o for o in (self.bp or {}).get("objectives", [])}

    @property
    def assets(self) -> list:
        if self._assets is None:
            self._assets = [r.data for r in list_records(self.s, self.pid, "asset")]
        return self._assets

    def items_for(self, skill_ids: set) -> list:
        """Items in the item bank (latest revision of every knowledge check) that measure any of these skills."""
        out = []
        for a in self.assets:
            c = (a.get("revisions") or {}).get(str(a.get("revision", 1))) or {}
            for it in c.get("items", []):
                if it.get("skill_id") in skill_ids:
                    out.append(dict(it, asset_id=a["asset_id"]))
        return out

    def outcome_checks(self) -> list:
        if "_oc" not in self.__dict__:
            self._oc = outmod.check(self.credit.get("course_outcomes", []), self.credit.get("program_outcomes", []), self.sm)
        return self._oc

    def credits(self) -> float:
        try:
            return float(self.credit.get("credits") or 0)
        except ValueError:
            return 0.0

    def weeks(self) -> int:
        return int(self.pr.get("duration_weeks") or len(self.courses) or 1)


def assess_hours(a: dict) -> float:
    return ASSESS_HOURS.get(a.get("type", ""), 1.0)


# ---------------------------------------------------------------- interaction plan (all profiles)
TOUCH = [
    ("announce", "Weekly announcement from the instructor"),
    ("discuss", "Discussion facilitation with instructor posts"),
    ("feedback", "Individual feedback on submitted work"),
    ("live", "Live session or office hours (1 hour)"),
    ("outreach", "Outreach to learners who are inactive or behind"),
]


@memo
def interaction(P: Program) -> dict:
    sv = saved(P.s, P.pid, "interaction") or {}
    weeks = sv.get("weeks", {})
    rows = []
    for i, c in enumerate(P.courses):
        default = ["announce", "discuss", "feedback", "live"] + (["outreach"] if i else [])
        types = weeks.get(c["course_id"], default)
        rows.append({"course_id": c["course_id"], "name": c["name"], "types": types, "n": len(types)})
    ok = bool(rows) and all(r["n"] >= 3 for r in rows)
    return {
        "rows": rows,
        "types": TOUCH,
        "instructor": sv.get("instructor", "Instructor of record"),
        "saved": sv,
        "ok": ok,
        "live_hours": {r["course_id"]: (1.0 if "live" in r["types"] else 0.0) for r in rows},
        "summary": (
            f"{len(rows)} weeks, at least three instructor-initiated touchpoints in each" if ok else "One or more weeks has fewer than three instructor-initiated touchpoints"
        ),
    }


@view("design", "interaction")
def v_interaction(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/interaction.html", "ip": interaction(P), "has_bp": bool(P.bp)}


@check("interaction_plan")
def c_interaction(P: Program):
    ip = interaction(P)
    return ip["ok"], ip["summary"], "design?tab=interaction"


# ---------------------------------------------------------------- assessment templates (all profiles)
def template_rows(P: Program) -> list:
    kind = P.profile["design_templates"].get("assessment", "performance")
    skills, objs = P.skills, P.objectives
    oc = P.outcome_checks() if P.credit.get("course_outcomes") else []
    thr = None
    if kind == "mastery":
        from .cbe import settings

        thr = settings(P)["threshold"]
    out = []
    for a in P.assessments:
        sk = [skills[x] for x in a.get("measured", []) if x in skills]
        names = [k.get("lightcast_skill_name") or k["name"] for k in sk]
        row = {"a": a, "skills": names, "objectives": [objs[o]["statement"] for o in a.get("objective_ids", []) if o in objs]}
        if kind == "performance":
            row["fields"] = [
                ("Scenario", f"A workplace situation in which an entry-level {P.pr.get('occupation') or 'worker'} must use {', '.join(names[:3]) or 'the target skills'}."),
                ("Demonstration", "The learner performs the task and submits the work product" + (" with a screen recording" if a.get("performance_task") else "") + "."),
                ("Rubric levels", "Developing | Approaching | Proficient | Advanced, one row per skill: " + ", ".join(names) + "."),
                ("Evidence captured", "Work product, rubric scores per skill, time on task (xAPI), reviewer comments."),
            ]
        elif kind == "graded":
            linked = [o for o in oc if set(x[0] for x in o["skills"]) & set(a.get("measured", []))]
            row["fields"] = [
                ("Course outcomes", "; ".join(f"CO{o['n']}" for o in linked) or "Not linked to a course outcome yet"),
                (
                    "Rubric criteria",
                    "; ".join(f"{n}: meets the outcome at the {o['bloom']} level" for n, o in zip(names, linked or [{"bloom": "stated"}] * len(names), strict=False)),
                ),
                ("Points and weight", f"{a.get('rubric_rows') or 4} criteria x 4 points; weight set in the grading guide."),
                ("Grading", "Auto-scored items" if a.get("auto_grade") == "score" else "Instructor graded with the rubric"),
            ]
        else:
            row["fields"] = [
                ("Competencies", ", ".join(names) or "Not linked"),
                ("Form", "Performance task with rubric" if a.get("performance_task") else "Item set drawn from the item bank"),
                ("Mastery threshold", f"{thr} percent"),
                ("Retake versions", "Drawn from the item bank; see Diagnostics for the versions available."),
            ]
        out.append(row)
    return out


@view("develop", "templates")
def v_templates(s, pid, profile, request):
    P = Program(s, pid, profile)
    return {"tpl": "method/templates.html", "rows": template_rows(P), "label": profile["design_templates"].get("assessment_label", "")}
