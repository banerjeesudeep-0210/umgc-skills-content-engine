"""Catalog listing and metadata for the client's storefront, search engines and credential registries.

One record, many outputs: every field is derived from the Program record (skills map, Blueprint, seat-time map,
credentials) or drafted for a person to confirm. Nothing is typed twice. The client owns and publishes the
storefront; we deliver the metadata as a feed with each release (schema.org Course JSON-LD, a CTDL-style
credential record, Open Badges alignments, and a catalog CSV with one row per Program and Course).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re

from . import config
from .db import Program, get_record, log, put_record
from .spec import get_spec, total_hours

TABS = [
    ("store", "Storefront", "Learner-facing fields. Plain language; claims must match what the Program measures."),
    ("skills", "Skills and jobs", "Lightcast names and IDs travel with the listing, so search and badges use the skills the Program assesses."),
    ("search", "Search", "For storefront search and search engines: the words learners actually use, not keyword stuffing."),
    ("feed", "Standards feed", "Generated from the fields above. The client loads the feed into its storefront and, if it chooses, credential registries."),
    ("internal", "Internal", "Never shown to learners. This is what makes content findable for reuse across Programs."),
]


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def fields(s, pid: int) -> dict:
    p = s.get(Program, pid)
    sp = get_spec(s, pid)
    pr = sp["program"]
    smr, bpr = get_record(s, pid, "skills_map"), get_record(s, pid, "blueprint")
    sm = smr.data if smr else {"skills": []}
    bp = bpr.data if bpr else {"courses": [], "objectives": [], "assessments": []}
    rec = get_record(s, pid, "catalog")
    st = rec.data if rec else {}
    conf, over = st.get("confirmed", {}), st.get("overrides", {})
    skills = sorted(sm["skills"], key=lambda k: (k.get("tier") != "Core", -k.get("priority_score", 0)))
    names = [k.get("lightcast_skill_name") or k["name"] for k in skills]
    hours = total_hours(sp)
    weeks, weekly = pr["duration_weeks"], pr["weekly_hours"]
    clos = [o["statement"] for o in bp.get("objectives", []) if o.get("level", "").lower().startswith("course")] or [o["statement"] for o in bp.get("objectives", [])][:5]
    occ = pr.get("lot_occupation") or pr.get("occupation") or ""
    forms = sorted({sp_.get("surface_form", "").lower() for k in skills for sp_ in k.get("source_spans", []) if sp_.get("surface_form")} - {""})
    short = f"Build {occ.lower() or 'job-ready'} skills in a hands-on, {pr.get('modality', 'online').split(',')[0].lower()} program built for working adults."
    meta = f"Learn {', '.join(names[:3]).lower()} and more in {weeks} weeks online. Hands-on practice{', aligned to ' + pr['credential'] if pr.get('credential') else ''}."
    credential = "Certificate and digital badge" + (f". Aligned to {pr['credential']}; the exam is taken separately." if pr.get("credential") else ".")
    rows = {
        "store": [
            ("title", "Title", p.name, "Program record", "auto"),
            ("short", "Short description", short, "Drafted from the Program record", "draft"),
            ("outcomes", "What you will learn", " | ".join(clos[:5]), "Blueprint objectives", "auto"),
            (
                "level",
                "Level and prerequisites",
                pr.get("prerequisites") or "Beginner. No prior experience in the field needed; basic computer skills help.",
                "Specification",
                "draft",
            ),
            (
                "effort",
                "Effort and format",
                f"{weeks} weeks, about {weekly:g} hours a week ({hours:g} learner hours). {pr.get('modality', 'Online')}. Up to {round(weeks * 1.5)} weeks to finish.",
                "Seat-time map",
                "auto",
            ),
            ("credential", "Credential", credential, "Credential record", "auto"),
            ("price", "Price and start dates", "Managed in the client's storefront", "Client", "client"),
        ],
        "skills": [
            ("skills", "Skills taught and assessed", ", ".join(names[:10]) + (f" (+{len(names) - 10})" if len(names) > 10 else ""), "Lightcast Open Skills", "auto"),
            (
                "occupation",
                "Occupation",
                (occ + (f", specialized: {pr['lot_specialized']}" if pr.get("lot_specialized") else "")) or "Set in Setup",
                "Lightcast Occupation Taxonomy",
                "auto",
            ),
            (
                "titles",
                "Job titles learners search",
                ", ".join(dict.fromkeys([pr.get("occupation", ""), occ, pr.get("lot_specialized", "")]).keys()).strip(", "),
                "Lightcast Titles",
                "draft",
            ),
            (
                "labor",
                "Labor market line",
                f"Postings for {sm.get('region_label', 'the region')} over the last 12 months, with source and date",
                "Lightcast Job Postings Analytics",
                "draft",
            ),
        ],
        "search": [
            ("keywords", "Keywords and synonyms", ", ".join((forms + [n.lower() for n in names])[:14]), "Lightcast names and surface forms", "draft"),
            ("slug", "URL slug", _slug(p.name), "Generated", "auto"),
            ("meta", "Meta description", meta[:158], "Drafted from the Program record", "draft"),
        ],
        "feed": [
            (
                "jsonld",
                "schema.org Course (JSON-LD)",
                "name, description, teaches, educationalLevel, timeRequired, coursePrerequisites, educationalCredentialAwarded, occupationalCategory, hasPart",
                "Generated",
                "auto",
            ),
            ("ctdl", "Credential record (CTDL style)", "Certificate with competencies, duration, learning method and occupation", "Generated", "auto"),
            ("badges", "Open Badges alignment", "Badge alignments carry Lightcast skill names and IDs", "Generated", "auto"),
            (
                "courses",
                "Course-level records",
                f"{len(bp.get('courses', []))} Courses, each with its own description, skills and hours, for stackable listings",
                "Generated",
                "auto",
            ),
            ("csv", "Catalog CSV", "One row per Program and Course, for upload tools", "Generated", "auto"),
        ],
        "internal": [
            (
                "ids",
                "Skill and objective IDs",
                f"{len(names)} Lightcast skill IDs, {len(bp.get('objectives', []))} objective IDs, Bloom and exit levels on every Module and item",
                "Trace",
                "auto",
            ),
            ("version", "Version and lineage", f"Release {p.release_version or 'not yet released'}", "Library", "auto"),
            ("rights", "Rights", "Client owned (work made for hire). Licensed media is tracked per asset and scoped to its Program.", "Asset records", "auto"),
            ("a11y", "Accessibility", "WCAG 2.1 AA checks on every asset; captions and transcripts on all media", "QA record", "auto"),
            ("perf", "Performance", "Completion, item statistics and open content tickets per Module", "Insights", "auto"),
        ],
    }
    out = {}
    for tab, items in rows.items():
        out[tab] = []
        for key, label, value, src, kind in items:
            v = over.get(key, value)
            c = conf.get(key)
            out[tab].append({"key": key, "label": label, "value": v, "src": src, "kind": kind, "confirmed": c})
    allf = [f for t in out.values() for f in t if f["kind"] != "client"]
    done = sum(1 for f in allf if f["kind"] == "auto" or f["confirmed"])
    return {
        "tabs": out,
        "done": done,
        "total": len(allf),
        "hours": hours,
        "names": names,
        "courses": bp.get("courses", []),
        "skills": skills,
        "spec": sp,
        "program": p,
        "updated": p.release_version,
    }


def confirm(s, pid: int, key: str, by: str, value: str | None = None):
    r = get_record(s, pid, "catalog")
    d = dict(r.data) if r else {}
    d.setdefault("confirmed", {})[key] = {"by": by, "at": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"}
    if value is not None and value.strip():
        d.setdefault("overrides", {})[key] = value.strip()
    put_record(s, pid, "catalog", "main", d)
    log(s, pid, by, "deliver", f"Catalog field '{key}' confirmed.")


def _val(f, tab, key):
    return next(x["value"] for x in f["tabs"][tab] if x["key"] == key)


def jsonld(s, pid: int) -> dict:
    f = fields(s, pid)
    pr = f["spec"]["program"]
    return {
        "@context": "https://schema.org",
        "@type": "Course",
        "name": _val(f, "store", "title"),
        "description": _val(f, "store", "short"),
        "teaches": f["names"],
        "educationalLevel": _val(f, "store", "level"),
        "timeRequired": f"PT{int(round(f['hours']))}H",
        "coursePrerequisites": _val(f, "store", "level"),
        "educationalCredentialAwarded": _val(f, "store", "credential"),
        "occupationalCategory": pr.get("lot_occupation") or pr.get("occupation"),
        "inLanguage": "en-US",
        "provider": {"@type": "CollegeOrUniversity", "name": "[Client institution]"},
        "keywords": _val(f, "search", "keywords"),
        "hasCourseInstance": {"@type": "CourseInstance", "courseMode": "online", "courseWorkload": f"PT{int(round(pr['weekly_hours']))}H per week"},
        "hasPart": [
            {
                "@type": "Course",
                "courseCode": c["course_id"],
                "name": c["name"],
                "timeRequired": f"PT{int(round(c.get('learner_hours') or 0))}H",
                "teaches": sorted({sk for m in c["modules"] for sk in m.get("skill_ids", [])}),
            }
            for c in f["courses"]
        ],
        "about": [
            {
                "@type": "DefinedTerm",
                "name": k.get("lightcast_skill_name") or k["name"],
                "termCode": k.get("lightcast_skill_id"),
                "inDefinedTermSet": "https://lightcast.io/open-skills",
            }
            for k in f["skills"]
        ],
    }


def ctdl(s, pid: int) -> dict:
    f = fields(s, pid)
    pr = f["spec"]["program"]
    return {
        "@type": "ceterms:Certificate",
        "ceterms:name": _val(f, "store", "title"),
        "ceterms:description": _val(f, "store", "short"),
        "ceterms:estimatedDuration": {"ceterms:exactDuration": f"PT{int(round(f['hours']))}H"},
        "ceterms:learningDeliveryType": "Online",
        "ceterms:occupationType": [{"ceterms:targetNodeName": pr.get("lot_occupation") or pr.get("occupation"), "ceterms:frameworkName": "Lightcast Occupation Taxonomy"}],
        "ceterms:teaches": [
            {
                "ceterms:targetNodeName": k.get("lightcast_skill_name") or k["name"],
                "ceterms:codedNotation": k.get("lightcast_skill_id"),
                "ceterms:frameworkName": "Lightcast Open Skills",
            }
            for k in f["skills"]
        ],
        "note": f"Generated by {config.PRODUCT_NAME}. Field names follow the Credential Engine CTDL vocabulary; the client's registry publisher maps and publishes.",
    }


def csv_bytes(s, pid: int) -> bytes:
    f = fields(s, pid)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["level", "code", "title", "description", "learner_hours", "skills", "lightcast_ids", "credential", "occupation"])
    pr = f["spec"]["program"]
    w.writerow(
        [
            "Program",
            _val(f, "search", "slug"),
            _val(f, "store", "title"),
            _val(f, "store", "short"),
            f["hours"],
            "; ".join(f["names"]),
            "; ".join(k.get("lightcast_skill_id") or "" for k in f["skills"]),
            _val(f, "store", "credential"),
            pr.get("lot_occupation") or pr.get("occupation"),
        ]
    )
    sk = {k["skill_id"]: k for k in f["skills"]}
    for c in f["courses"]:
        ids = sorted({x for m in c["modules"] for x in m.get("skill_ids", [])})
        w.writerow(
            [
                "Course",
                c["course_id"],
                c["name"],
                f"{len(c['modules'])} Modules",
                c.get("learner_hours"),
                "; ".join(sk[i].get("lightcast_skill_name") or sk[i]["name"] for i in ids if i in sk),
                "; ".join(sk[i].get("lightcast_skill_id") or "" for i in ids if i in sk),
                "",
                "",
            ]
        )
    return buf.getvalue().encode()


def feed_json(s, pid: int) -> bytes:
    return json.dumps({"schema_org": jsonld(s, pid), "ctdl": ctdl(s, pid)}, indent=2).encode()
