"""Methodology profiles: the instructional design method a Program follows, as configuration on one shared spine.

A profile is selected from the program type (and, for credit, from length or competency-based) when the Program is
created. It is versioned and stored in the database, so a Program pinned to a version keeps reading that version's
labels, intake rules, templates, checks, release checklist and prompt pack even after a newer version ships.
It is locked at Gate 1; a change after that is allowed but always leaves an audit entry with a reason.

Rule for page code: read labels, tabs, templates, checks and prompts from the profile. Never branch on program type.
"""

from __future__ import annotations

import copy

from sqlalchemy import select

from .db import Gate, MethodologyProfile, Program, log, session

POLICY_160 = {
    "name": "UMGC Policy 160.00, Credit Hour Definition",
    "url": "https://www.umgc.edu/administration/policies-and-reporting/policies/academic-affairs/credit-hour-definition",
    "categories": ["Assigned activities", "Reading course content (syllabus excluded)", "Faculty time answering student questions", "Online conference activities"],
}

_PROMPTS_BASE = {"define.skills": "1.0", "design.blueprint": "1.0", "build.asset": "1.0", "tutor.answer": "1.0", "catalog.listing": "1.0"}

SEED: list[dict] = [
    {
        "key": "noncredit_occupation",
        "version": "1.0",
        "name": "Noncredit, occupation-first",
        "short": "Noncredit",
        "program_type": "workforce",
        "entry_anchor": "occupation",
        "description": "Starts from the target occupation and industry credential: job task analysis (DACUM), competency-based design and whole-task practice (4C/ID).",
        "methods": ["Job task analysis (DACUM)", "Competency-based design", "Whole-task practice (4C/ID)"],
        "unit_of_time": "Clock hours",
        "assessment": "Performance demonstrations and credential exam alignment",
        "release_gate": "Workforce Pell readiness check",
        "intake_schema": {
            "required": ["name", "occupation", "duration_weeks", "weekly_hours"],
            "optional": ["credential", "lot_name", "specialized", "subject_area", "audience", "sources"],
        },
        "design_templates": {
            "blueprint": "task > competency > Lightcast skill > performance criterion",
            "blueprint_from": "skills",
            "sequence": "whole_task",
            "sequence_label": "Whole-task sequence: learning task, supporting information, just-in-time procedure, part-task practice, simple to complex",
            "time_map": "clock_hours",
            "time_map_label": "Clock-hour map: instruction, practice and assessment hours per Module",
            "assessment": "performance",
            "assessment_label": "Performance assessment: scenario, demonstration, rubric with level descriptors, evidence captured",
        },
        "clock_hour_min": 150,
        "clock_hour_max": 599,
        "weeks_min": 8,
        "weeks_max_exclusive": 15,
        "checks": [
            {"id": "task_validated", "label": "Every task validated by an employer", "stage": "define"},
            {"id": "skill_task_link", "label": "Every skill links to at least one task", "stage": "define"},
            {"id": "coverage_rules", "label": "Core skills assessed twice, once in a performance task", "stage": "design"},
            {"id": "whole_task_order", "label": "Learning tasks run simple to complex", "stage": "design"},
            {"id": "clock_hours", "label": "Clock hours add up per Module and fall in the 150 to 599 range", "stage": "design"},
            {"id": "interaction_plan", "label": "Instructor-initiated contact every week (not correspondence)", "stage": "design"},
            {"id": "credential_alignment", "label": "Every exam objective mapped to an item or demonstration", "stage": "build"},
        ],
        "release_checklist": [
            {"id": "pell_hours", "label": "150 to 599 clock hours", "evidence": "Clock-hour map"},
            {"id": "pell_weeks", "label": "At least 8 and under 15 weeks", "evidence": "Specification"},
            {"id": "pell_interaction", "label": "Regular and substantive instructor interaction scheduled", "evidence": "Interaction plan"},
            {"id": "pell_not_direct", "label": "Progress is measured in clock or credit hours, not direct assessment", "evidence": "Profile"},
            {"id": "pell_credential", "label": "Recognized credential named", "evidence": "Specification"},
            {"id": "pell_demand", "label": "In-demand occupation evidence attached", "evidence": "Lightcast data or state list"},
            {"id": "pell_employer", "label": "Employer validation on file", "evidence": "Task list validations"},
            {"id": "pell_completion", "label": "Completion definition and placement data source recorded", "evidence": "Specification"},
            {"id": "pell_crosswalk", "label": "Crosswalk to credit present", "evidence": "Crosswalk"},
        ],
        "release_detail": "pell_rubric",
        "release_note": "Shows readiness, never eligibility: approval belongs to the Governor and the Secretary of Education.",
        "prompt_pack": {"key": "noncredit_occupation", "version": "1.0", "prompts": dict(_PROMPTS_BASE)},
        "ui": {
            "track": "Workforce",
            "catalog_badge": "CERTIFICATE",
            "section_labels": {},
            "tabs_prepend": {},
            "tabs_insert": {
                "skills": [["map", "tasks", "Task list"]],
                "design": [
                    ["assessments", "competency_map", "Competency map"],
                    ["competency_map", "sequence", "Whole-task sequence"],
                    ["sequence", "timemap", "Clock-hour map"],
                    ["timemap", "interaction", "Interaction plan"],
                ],
                "develop": [["board", "templates", "Assessment templates"], ["templates", "credential", "Credential alignment"]],
                "quality": [["deliverables", "gate_check", "Workforce Pell readiness"]],
                "trace": [["explorer", "crosswalk", "Crosswalk"]],
            },
            "tab_labels": {},
            "gate1_approver": "Client Program Lead",
        },
    },
    {
        "key": "credit_term",
        "version": "1.0",
        "name": "Credit, term-based, outcomes-first",
        "short": "Credit, term-based",
        "program_type": "credit",
        "entry_anchor": "outcomes",
        "description": "Starts from program and course outcomes, students and prerequisites: Backward Design run through ADDIE, with weekly workload on the credit-hour standard.",
        "methods": ["Backward Design", "ADDIE"],
        "unit_of_time": "Credit hours and weekly workload",
        "assessment": "Graded assessments aligned to outcomes, Bloom leveled",
        "release_gate": "Course quality review and faculty approval",
        "hours_per_credit_min": 42,
        "hours_per_credit_max": 45,
        "credit_hour_policy": POLICY_160,
        "intake_schema": {
            "required": ["name", "course_outcomes", "credits", "duration_weeks"],
            "optional": ["course_code", "level", "catalog_description", "program_outcomes", "prerequisites", "occupation", "sources"],
        },
        "design_templates": {
            "blueprint": "course outcome > assessment > learning activity > material",
            "blueprint_from": "outcomes",
            "sequence": "backward_design",
            "sequence_label": "Backward Design: outcomes, then evidence, then learning activities; Bloom levels rise across weeks",
            "time_map": "workload",
            "time_map_label": "Workload calculator on the credit-hour standard (42 to 45 hours per credit)",
            "assessment": "graded",
            "assessment_label": "Graded assessment: rubric criteria tied to course outcomes, points and weight",
        },
        "checks": [
            {"id": "outcome_measurable", "label": "Every outcome has an observable verb and one performance", "stage": "define"},
            {"id": "alignment_complete", "label": "Every outcome has an assessment; every assessment has an outcome", "stage": "design"},
            {"id": "bloom_rising", "label": "Bloom levels rise across weeks; the capstone meets the outcome's level", "stage": "design"},
            {"id": "workload_range", "label": "Workload within the credit-hour range", "stage": "design"},
            {"id": "interaction_plan", "label": "Instructor-initiated touchpoints every week", "stage": "design"},
        ],
        "release_checklist": [
            {"id": "qr_alignment", "label": "Alignment complete (outcomes, assessments, activities, materials)", "evidence": "Alignment map"},
            {"id": "qr_workload", "label": "Workload within the credit-hour range", "evidence": "Equivalency record"},
            {"id": "qr_interaction", "label": "Interaction plan present", "evidence": "Interaction plan"},
            {"id": "qr_a11y", "label": "Accessibility checks pass", "evidence": "Accessibility record"},
            {"id": "qr_faculty", "label": "Faculty approval by a named person", "evidence": "Gate record"},
        ],
        "release_detail": "quality_review",
        "release_note": "Our QM-aligned checklist ships with the product; the client can load its own Quality Matters standards under its subscription.",
        "prompt_pack": {"key": "credit_term", "version": "1.0", "prompts": dict(_PROMPTS_BASE)},
        "ui": {
            "track": "Credit-bearing",
            "catalog_badge": "CREDIT-BEARING",
            "section_labels": {"skills": "Outcomes and skills"},
            "tabs_prepend": {"skills": [["outcomes", "Course outcomes"]]},
            "tabs_insert": {
                "design": [
                    ["assessments", "alignment", "Alignment"],
                    ["alignment", "bloom", "Bloom leveling"],
                    ["bloom", "timemap", "Workload calculator"],
                    ["timemap", "interaction", "Interaction plan"],
                ],
                "develop": [["board", "templates", "Assessment templates"], ["templates", "kit", "Instructor kit"]],
                "quality": [["deliverables", "gate_check", "Course quality review"]],
                "trace": [["explorer", "crosswalk", "Crosswalk"]],
            },
            "tab_labels": {"skills.validation": "Validation and Gate 1 (faculty)"},
            "gate1_approver": "Faculty course chair",
        },
    },
    {
        "key": "credit_cbe",
        "version": "1.0",
        "name": "Credit, competency-based (untimed)",
        "short": "Credit, competency-based",
        "program_type": "credit",
        "entry_anchor": "outcomes",
        "description": "Program outcomes broken into competencies with mastery-based progression. Course-based competency education mapped to credit hours; not a direct assessment program.",
        "methods": ["Backward Design", "Mastery-based progression"],
        "unit_of_time": "Credit hours by documented equivalency; pace varies by learner",
        "assessment": "Mastery assessments with a set threshold and retakes",
        "release_gate": "Course quality review, equivalency record and faculty approval",
        "hours_per_credit_min": 42,
        "hours_per_credit_max": 45,
        "credit_hour_policy": POLICY_160,
        "mastery_threshold_pct": 80,
        "workforce_pell": False,
        "intake_schema": {
            "required": ["name", "course_outcomes", "credits"],
            "optional": ["course_code", "level", "catalog_description", "program_outcomes", "prerequisites", "occupation", "sources"],
        },
        "design_templates": {
            "blueprint": "outcome > competency > mastery assessment > learning resources",
            "blueprint_from": "outcomes",
            "sequence": "mastery",
            "sequence_label": "Mastery-based: diagnostic, learn, prove mastery at the threshold, retake from the item bank",
            "time_map": "pacing_guide",
            "time_map_label": "Pacing guide: recommended pace, minimum pace and the 150 percent time marker",
            "assessment": "mastery",
            "assessment_label": "Mastery assessment: performance task or item set, rubric, threshold, retake versions from the item bank",
        },
        "retakes": {"max": 2, "versions": 3, "wait_hours": 24, "items_per_version": 5},
        "checks": [
            {"id": "outcome_measurable", "label": "Every outcome has an observable verb and one performance", "stage": "define"},
            {"id": "competency_mastery", "label": "Every competency has a mastery statement and a Lightcast skill", "stage": "define"},
            {"id": "mastery_assessment", "label": "Every competency has a mastery assessment with a threshold", "stage": "design"},
            {"id": "retake_versions", "label": "Retake versions exist in the item bank", "stage": "build"},
            {"id": "interaction_plan", "label": "Instructor-initiated contact on a schedule (not correspondence)", "stage": "design"},
        ],
        "release_checklist": [
            {"id": "qr_alignment", "label": "Alignment complete (outcomes, competencies, assessments, resources)", "evidence": "Competency map"},
            {"id": "qr_workload", "label": "Expected effort within the credit-hour range", "evidence": "Equivalency record"},
            {"id": "qr_interaction", "label": "Interaction plan present", "evidence": "Interaction plan"},
            {"id": "qr_a11y", "label": "Accessibility checks pass", "evidence": "Accessibility record"},
            {"id": "cbe_mastery", "label": "Every competency has a mastery assessment with a threshold", "evidence": "Competency map"},
            {"id": "cbe_retakes", "label": "Retake versions exist", "evidence": "Item bank"},
            {"id": "cbe_equivalency", "label": "Equivalency record complete", "evidence": "Equivalency record"},
            {"id": "qr_faculty", "label": "Faculty approval by a named person", "evidence": "Gate record"},
        ],
        "release_detail": "quality_review",
        "release_note": "Course-based competency education mapped to credit hours. Not a direct assessment program, which needs separate federal and accreditor approval. Not used for Workforce Pell Programs.",
        "prompt_pack": {"key": "credit_cbe", "version": "1.0", "prompts": dict(_PROMPTS_BASE)},
        "ui": {
            "track": "Credit-bearing",
            "catalog_badge": "CREDIT-BEARING | COMPETENCY-BASED",
            "section_labels": {"skills": "Outcomes and competencies"},
            "tabs_prepend": {"skills": [["outcomes", "Course outcomes"], ["cbe", "Competencies"]]},
            "tabs_insert": {
                "design": [
                    ["assessments", "alignment", "Alignment"],
                    ["alignment", "mastery", "Mastery and retakes"],
                    ["mastery", "timemap", "Pacing guide"],
                    ["timemap", "interaction", "Interaction plan"],
                    ["interaction", "equivalency", "Equivalency record"],
                ],
                "develop": [["board", "templates", "Assessment templates"], ["templates", "diagnostics", "Diagnostics"]],
                "quality": [["deliverables", "gate_check", "Course quality review"]],
                "trace": [["explorer", "crosswalk", "Crosswalk"]],
            },
            "tab_labels": {"skills.validation": "Validation and Gate 1 (faculty)", "skills.competencies": "Skill groups"},
            "gate1_approver": "Faculty course chair",
        },
    },
]

SEED_BY_KEY = {p["key"]: p for p in SEED}
DEFAULT_KEY = "noncredit_occupation"


def key_for(program_type: str | None, competency_based: bool = False) -> str:
    """Program type (and, for credit, length or competency-based) sets the profile."""
    if (program_type or "workforce").startswith("credit"):
        return "credit_cbe" if competency_based else "credit_term"
    return DEFAULT_KEY


def key_for_brief(brief: dict | None) -> str:
    b = brief or {}
    return key_for(b.get("program_type"), bool((b.get("credit") or {}).get("competency_based")))


def ensure_seeded(s) -> None:
    """Insert any profile version defined in code that the database lacks. Idempotent; never edits a stored version."""
    have = {(r.key, r.version) for r in s.execute(select(MethodologyProfile)).scalars()}
    for p in SEED:
        if (p["key"], p["version"]) not in have:
            s.add(MethodologyProfile(key=p["key"], version=p["version"], name=p["name"], program_type=p["program_type"], definition=copy.deepcopy(p)))
    s.flush()


def latest(s, key: str) -> MethodologyProfile:
    ensure_seeded(s)
    rows = list(s.execute(select(MethodologyProfile).where(MethodologyProfile.key == key)).scalars())
    return max(rows, key=lambda r: [int(x) for x in r.version.split(".")])


def assign(s, p: Program, key: str, by: str, reason: str = "") -> MethodologyProfile:
    """Attach the latest version of a profile to a Program. After Gate 1 the change needs a reason and is audited."""
    row = latest(s, key)
    old = (p.methodology_profile_id, p.methodology_profile_version)
    if old == (row.id, row.version):
        return row
    was = s.get(MethodologyProfile, old[0]) if old[0] else None
    locked = is_locked(s, p.id)
    p.methodology_profile_id, p.methodology_profile_version = row.id, row.version
    if was is None:
        log(s, p.id, by, "define", f"Methodology profile set: {row.name} v{row.version}.")
    else:
        msg = f"Methodology profile changed from {was.name} v{was.version} to {row.name} v{row.version}"
        log(s, p.id, by, "define", f"{msg} after the Gate 1 lock. Reason: {reason or 'none given'}." if locked else f"{msg}.")
    return row


def is_locked(s, pid: int) -> bool:
    g = s.execute(select(Gate).where(Gate.program_id == pid, Gate.gate_key == "client.skills_map")).scalars().first()
    return bool(g and g.status == "approved")


def definition(s, p: Program) -> dict:
    """The profile definition this Program is pinned to. Programs created before profiles existed are backfilled."""
    row = s.get(MethodologyProfile, p.methodology_profile_id) if p.methodology_profile_id else None
    if row is None:
        row = assign(s, p, key_for_brief(p.brief), "System (backfill)")
    d = dict(row.definition)
    d["_id"], d["_version"] = row.id, row.version
    return d


def for_program(s, pid: int) -> dict:
    return definition(s, s.get(Program, pid))


def for_pid(pid: int) -> dict:
    with session() as s:
        return for_program(s, pid)


def all_latest(s) -> list[dict]:
    ensure_seeded(s)
    return [dict(latest(s, p["key"]).definition) for p in SEED]


# ---- labels and tabs for page code (the only place that knows about tracks)
def section_label(profile: dict, key: str, default: str) -> str:
    return (profile.get("ui") or {}).get("section_labels", {}).get(key, default)


def tabs(profile: dict, section: str, base: list) -> list:
    ui = profile.get("ui") or {}
    t = [tuple(x) for x in ui.get("tabs_prepend", {}).get(section, [])] + list(base)
    for after, key, label in ui.get("tabs_insert", {}).get(section, []):
        i = next((n for n, (k, _) in enumerate(t) if k == after), len(t) - 1)
        t.insert(i + 1, (key, label))
    lab = ui.get("tab_labels", {})
    out = [(k, lab.get(f"{section}.{k}", label)) for k, label in t]
    # the gate check page holds the Pell readiness check only for a Program sized for Pell; the tab name covers both
    return [(k, "Release readiness" if label == "Workforce Pell readiness" else label) for k, label in out]
