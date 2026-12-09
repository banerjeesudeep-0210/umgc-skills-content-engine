"""Library and reuse: every Course, Module and assessment built under the contract, searchable by skill and metadata,
matched automatically against a new Program's skills, and pulled into it by link or by copy with its lineage.

Rules the product enforces:
  * Matches are suggestions. Nothing enters a Program until a person pulls it.
  * A pulled item lands as a draft in the target Program and goes through the target's own checks and gates.
  * Link keeps the source version on record; a newer source revision shows as an update to accept, never a silent change.
  * Copy keeps "derived from" lineage. Content with an open likely-content-issue flag is suggested as "adapt after fix".
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import re

from sqlalchemy import select

from . import analytics
from .db import Program, get_record, list_records, log, put_record

STOP = set(
    ["a", "an", "and", "the", "of", "to", "in", "for", "on", "with", "by", "from", "at", "is", "are", "be", "or", "as", "that", "this", "into", "your", "you", "their", "it"]
)
# A few cross-domain synonyms. Lightcast names and the surface forms Lightcast found in sources are added per skill.
SYNONYMS = {
    "incident response": ["incident handling", "security incident management", "ir"],
    "siem": ["security information and event management", "log monitoring"],
    "identity and access management": ["iam", "access control", "least privilege"],
    "project management": ["pm", "project planning"],
    "vulnerability scanning": ["vulnerability assessment", "vuln scanning"],
    "firewall": ["firewalls", "network firewall"],
}


def _tok(t: str) -> set:
    return {w for w in re.findall(r"[a-z0-9+#]+", (t or "").lower()) if w not in STOP and len(w) > 1}


def _now():
    return dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"


def index(s, visible: set | None = None) -> list[dict]:
    """One row per reusable Module or assessment across Programs the viewer can see."""
    out = []
    for p in s.execute(select(Program).order_by(Program.id)).scalars():
        if visible is not None and p.id not in visible:
            continue
        if (p.brief or {}).get("archived"):
            continue
        bpr = get_record(s, p.id, "blueprint")
        smr = get_record(s, p.id, "skills_map")
        if not bpr or not smr:
            continue
        bp, sm = bpr.data, smr.data
        skills = {k["skill_id"]: k for k in sm["skills"]}
        assets = {r.key: r.data for r in list_records(s, p.id, "asset")}
        an = analytics.get(s, p.id) if p.release_version else None
        health = {x["id"]: x for x in (an or {}).get("flagged", [])}
        for c in bp["courses"]:
            for m in c["modules"]:
                key = f"M-{m['module_id']}"
                a = assets.get(key, {})
                out.append(_row(p, c, m["module_id"], m["title"], "Module", m.get("skill_ids", []), skills, a, health.get(m["module_id"]), m.get("minutes"), bp))
        for x in bp["assessments"]:
            c = next((c for c in bp["courses"] if c["course_id"] == x["course_id"]), {"course_id": x["course_id"], "name": ""})
            a = assets.get(f"A-{x['assessment_id']}", {})
            out.append(_row(p, c, x["assessment_id"], x["name"], x["type"].capitalize(), x.get("measured", []), skills, a, health.get(x["assessment_id"]), None, bp))
    # usage counts from reuse links
    used = {}
    for p in s.execute(select(Program)).scalars():
        for r in list_records(s, p.id, "reuse"):
            k = (r.data.get("source_program"), r.data.get("source_ref"))
            used.setdefault(k, []).append(p.name)
    for row in out:
        row["used_in"] = used.get((row["program_id"], row["ref"]), [])
    return out


def _row(p, c, ref, title, kind, skill_ids, skills, a, flag, minutes, bp):
    names, lc_ids, forms = [], [], set()
    for sk in skill_ids:
        k = skills.get(sk, {})
        names.append(k.get("lightcast_skill_name") or k.get("name") or sk)
        if k.get("lightcast_skill_id"):
            lc_ids.append(k["lightcast_skill_id"])
        forms |= {sp.get("surface_form", "").lower() for sp in k.get("source_spans", []) if sp.get("surface_form")}
    obj_text = " ".join(o["statement"] for o in bp.get("objectives", []) if ref in (o.get("module_ids") or []) or o["objective_id"] == ref)
    rev = a.get("revision", 0) if a.get("revisions") else 0
    checks = a.get("checks", {}).get(str(rev), {}) if isinstance(a.get("checks"), dict) else {}
    return {
        "program_id": p.id,
        "program": p.name,
        "version": p.release_version or "draft",
        "course_id": c["course_id"],
        "course": c.get("name", ""),
        "ref": ref,
        "title": title,
        "kind": kind,
        "skill_ids": list(skill_ids),
        "skills": names,
        "lightcast_ids": lc_ids,
        "surface_forms": sorted(forms - {""}),
        "objectives": obj_text,
        "revision": rev,
        "state": a.get("state", "planned"),
        "minutes": minutes,
        "health": (flag or {}).get("health", "ok") if p.release_version else "in build",
        "flag": flag,
        "levels": sorted({skills.get(sk, {}).get("exit_level", "") for sk in skill_ids} - {""}),
        "rights": a.get("rights") or "Client owned (work made for hire)",
        "accessibility": "WCAG 2.1 AA checked" if (checks or {}).get("findings") is not None else "Not yet checked",
    }


def expand(q: str, rows: list[dict]) -> list[str]:
    """The query plus Lightcast names, Lightcast surface forms and known synonyms that relate to it."""
    ql = q.lower().strip()
    terms = {ql} if ql else set()
    for k, v in SYNONYMS.items():
        if ql and (ql == k or ql in v):
            terms |= {k, *v}
    qt = _tok(ql)
    for r in rows:
        for nm in (n.lower() for n in r["skills"]):
            if ql and (ql in nm or nm in ql):
                terms.add(nm)
                # surface forms Lightcast found for this skill in the sources, only when they share a word with the query
                terms |= {f for f in r["surface_forms"] if _tok(f) & (qt | _tok(nm))}
    return sorted(t for t in terms if t)


def search(rows: list[dict], q: str = "", kind: str = "", program: str = "", health: str = "") -> tuple[list[dict], list[str]]:
    terms = expand(q, rows)
    out = []
    for r in rows:
        if kind and r["kind"].lower() != kind.lower():
            continue
        if program and str(r["program_id"]) != program:
            continue
        if health and r["health"] != health:
            continue
        if terms:
            hay = " ".join([r["title"], " ".join(r["skills"]), " ".join(r["surface_forms"]), r["objectives"], r["course"]]).lower()
            w = lambda t: 10 if t == q.lower().strip() else 1  # the words the person typed count most
            score = sum(w(t) * (3 if t in r["title"].lower() else (2 if t in " ".join(r["skills"]).lower() else 1)) for t in terms if t in hay)
            if not score:
                continue
            r = dict(r, _score=score)
        out.append(r)
    out.sort(key=lambda r: (-r.get("_score", 0), r["program"], r["course_id"], r["ref"]))
    return out, [t for t in terms if t != q.lower().strip()]


def matches(s, pid: int) -> list[dict]:
    """For each skill in this Program, the best existing Module in another Program, with the evidence and a suggestion."""
    smr = get_record(s, pid, "skills_map")
    if not smr:
        return []
    sm = smr.data
    rows = [r for r in index(s) if r["program_id"] != pid and r["kind"] == "Module"]
    plan = (get_record(s, pid, "reuse_plan") or type("x", (), {"data": {}})).data or {}
    from .method.crosswalk import paired_ids

    paired = paired_ids(s, pid)
    out = []
    for k in sm["skills"]:
        lc, name = k.get("lightcast_skill_id"), (k.get("lightcast_skill_name") or k["name"]).lower()
        best = None
        for r in rows:
            same_id = bool(lc and lc in r["lightcast_ids"])
            same_name = name in [x.lower() for x in r["skills"]]
            if not (same_id or same_name):
                continue
            a, b = _tok(k["statement"] + " " + k["name"]), _tok(r["objectives"] + " " + r["title"] + " " + " ".join(r["skills"]))
            sim = round(len(a & b) / max(1, len(a | b)), 2)
            level = k.get("exit_level") in r["levels"]
            score = round(60 + 25 * min(1.0, sim * 2) + (10 if level else 0) + (5 if same_id else 0))
            if r["health"] == "issue":
                score -= 5
            if r["program_id"] in paired:
                score += 5  # the Crosswalk pairs these Programs: prefer content from the other track
            if not best or score > best["score"]:
                best = {"row": r, "score": min(score, 99), "similarity": sim, "level_fit": level, "same_id": same_id}
        if best:
            r = best["row"]
            if r["health"] == "issue":
                rec, why = "Adapt after fix", "The source has an open likely-content-issue flag. Do not copy a known problem: wait for its fix, then adapt."
            elif best["score"] >= 88 and best["level_fit"]:
                rec, why = "Reuse as is", "Same skill, same exit level and closely matching objectives."
            elif best["score"] >= 72:
                rec, why = "Adapt", "Same skill; the level, context or examples differ enough to need adapting."
            else:
                rec, why = "Build new", "Related content only. Link it as background reading at most."
            out.append(
                {
                    "skill_id": k["skill_id"],
                    "skill": k.get("lightcast_skill_name") or k["name"],
                    "tier": k.get("tier"),
                    "exit_level": k.get("exit_level"),
                    "match": r,
                    "score": best["score"],
                    "similarity": best["similarity"],
                    "level_fit": best["level_fit"],
                    "same_id": best["same_id"],
                    "recommendation": rec,
                    "why": why,
                    "plan": plan.get(k["skill_id"], {}).get("decision"),
                }
            )
        else:
            out.append(
                {
                    "skill_id": k["skill_id"],
                    "skill": k.get("lightcast_skill_name") or k["name"],
                    "tier": k.get("tier"),
                    "exit_level": k.get("exit_level"),
                    "match": None,
                    "score": None,
                    "recommendation": "Build new",
                    "why": "Nothing in the library teaches this skill.",
                    "plan": plan.get(k["skill_id"], {}).get("decision"),
                }
            )
    return out


def set_plan(s, pid: int, skill_id: str, decision: str, by: str):
    r = get_record(s, pid, "reuse_plan")
    d = dict(r.data) if r else {}
    d[skill_id] = {"decision": decision, "by": by, "at": _now()}
    put_record(s, pid, "reuse_plan", "main", d)
    log(s, pid, by, "design", f"Reuse plan: {skill_id} set to {decision}.")


CONTEXT = re.compile(r"\b(Week \d+|Module \d+\.\d+|Course \d+|Lab \d+|Knowledge Check \d+)\b")


def source_content(s, src_pid: int, ref: str, kind: str):
    key = f"M-{ref}" if kind == "Module" else f"A-{ref}"
    r = get_record(s, src_pid, "asset", key)
    if not r or not r.data.get("revisions"):
        return None, None, 0
    a = r.data
    return copy.deepcopy(a["revisions"].get(str(a["revision"]))), a, a["revision"]


def checks_for(s, pid: int, src_pid: int, content, src_asset: dict, mode: str, src_name: str) -> list[dict]:
    out = []
    text = json.dumps(content or {})
    refs = sorted(set(CONTEXT.findall(text)))
    if src_name and src_name.lower() in text.lower():
        refs.append(f"the name {src_name}")
    tsm = get_record(s, pid, "skills_map").data
    tnames = {(k.get("lightcast_skill_name") or k["name"]).lower() for k in tsm["skills"]}
    ssm = get_record(s, src_pid, "skills_map").data
    ss = {k["skill_id"]: k for k in ssm["skills"]}
    missing = [
        ss[x].get("lightcast_skill_name") or ss[x]["name"]
        for x in src_asset.get("skill_ids", [])
        if x in ss and (ss[x].get("lightcast_skill_name") or ss[x]["name"]).lower() not in tnames
    ]
    if mode == "link":
        out.append(
            {
                "ok": True,
                "t": f"Linked to revision {src_asset['revision']} of the source",
                "s": "Updates to the source arrive here as proposals you accept. Nothing changes during a live cohort.",
            }
        )
    else:
        out.append({"ok": True, "t": "Copied into a draft, lineage kept", "s": f"Derived from {src_name} {src_asset['asset_id']} r{src_asset['revision']}."})
    if refs:
        out.append(
            {
                "ok": False,
                "t": f"{len(refs)} reference(s) to the source Program",
                "s": "Mentions of "
                + ", ".join(refs[:4])
                + (
                    " show as is in a linked item. Approve neutral wording at the source, or switch to copy and adapt."
                    if mode == "link"
                    else " need rewording for this Program. Edit them in the draft before submitting."
                ),
            }
        )
    if missing:
        out.append(
            {
                "ok": False,
                "t": "Skills not in this Program's skills map",
                "s": "The source also teaches " + ", ".join(missing) + ". Add them to the skills map or remove those passages.",
            }
        )
    if src_asset.get("licensed_media"):
        out.append({"ok": False, "t": "Licensed media scoped to the source Program", "s": "Replace it with client-owned media before release."})
    out.append({"ok": True, "t": "Same checks and gates as any draft", "s": "Automated checks run on submit; the subject matter expert reviews what changed."})
    return out


def pull(s, pid: int, target_ref: str, src_pid: int, src_ref: str, kind: str, mode: str, by: str, role: str) -> tuple[str, list[dict]]:
    """Pull a library item into this Program as a draft (or into the build plan if the target asset does not exist yet)."""
    src_p = s.get(Program, src_pid)
    content, src_asset, src_rev = source_content(s, src_pid, src_ref, kind)
    if content is None:
        return "That item has no drafted content yet.", []
    key = f"M-{target_ref}" if kind == "Module" else f"A-{target_ref}"
    chk = checks_for(s, pid, src_pid, content, src_asset, mode, src_p.name)
    put_record(
        s,
        pid,
        "reuse",
        key,
        {
            "target": key,
            "mode": mode,
            "kind": kind,
            "source_program": src_pid,
            "source_program_name": src_p.name,
            "source_ref": src_ref,
            "source_asset": src_asset["asset_id"],
            "source_revision": src_rev,
            "source_version": src_p.release_version or "draft",
            "by": by,
            "at": _now(),
            "checks": chk,
        },
    )
    tgt = get_record(s, pid, "asset", key)
    if tgt and tgt.data.get("revisions"):
        a = dict(tgt.data)
        a["draft"] = {
            "content": content,
            "base_revision": a["revision"],
            "edited_by": by,
            "role": role,
            "edited_at": _now(),
            "history": [],
            "editors": [by],
            "from_library": f"{src_p.name} {src_asset['asset_id']} r{src_rev} ({mode})",
        }
        put_record(s, pid, "asset", key, a)
        where = "as a draft on the asset. Open it in the editor, adapt it and submit"
    else:
        where = "into the build plan. It replaces the AI draft when this asset is built"
    log(s, pid, by, "design", f"{key} pulled from the library ({mode}): {src_p.name} {src_asset['asset_id']} r{src_rev}, {where}.")
    return "", chk


def updates(s, pid: int) -> list[dict]:
    """Linked items whose source has moved on: offered as updates to accept, never applied silently."""
    out = []
    for r in list_records(s, pid, "reuse"):
        d = r.data
        if d.get("mode") != "link":
            continue
        _, a, rev = source_content(s, d["source_program"], d["source_ref"], d.get("kind", "Module"))
        if a and rev > d.get("source_revision", 0):
            out.append(dict(d, latest_revision=rev))
    return out
