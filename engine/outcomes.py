"""Credit-bearing intake: faculty-owned course outcomes, checked (never written) by the studio.

Checks per outcome: one observable verb, its Bloom level, measurability, and coverage of the program outcomes it
serves. Lightcast tags the skills each outcome contains, so credit outcomes carry the same skill IDs as workforce
content (the bridge for stackable pathways and credit evaluation)."""

from __future__ import annotations

import re

BLOOM = {
    "Remember": "define list identify name recall recognize state label",
    "Understand": "explain describe summarize classify interpret discuss distinguish paraphrase",
    "Apply": "apply implement use configure execute demonstrate solve operate perform",
    "Analyze": "analyze compare contrast differentiate examine investigate diagnose troubleshoot",
    "Evaluate": "evaluate assess justify critique recommend prioritize defend judge",
    "Create": "create design develop construct formulate plan produce compose author",
}
VAGUE = {"understand", "know", "learn", "appreciate", "be aware", "become familiar", "grasp", "realize"}
VERB = {w: lvl for lvl, ws in BLOOM.items() for w in ws.split()}
STOP = set(
    ["a", "an", "and", "the", "of", "to", "in", "for", "on", "with", "by", "from", "at", "is", "are", "be", "or", "as", "that", "this", "into", "their", "it", "using", "use"]
)


def _stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _tok(t):
    return {_stem(w) for w in re.findall(r"[a-z]+", t.lower()) if w not in STOP and len(w) > 2}


def check(outcomes: list[str], program_outcomes: list[str], skills_map: dict | None) -> list[dict]:
    names = []
    if skills_map:
        for k in skills_map.get("skills", []):
            nm = k.get("lightcast_skill_name") or k["name"]
            forms = {nm.lower()} | {sp.get("surface_form", "").lower() for sp in k.get("source_spans", []) if sp.get("surface_form")}
            names.append((k["skill_id"], nm, k.get("lightcast_skill_id"), forms - {""}))
    out = []
    for i, o in enumerate([x.strip() for x in outcomes if x.strip()], start=1):
        words = re.findall(r"[a-z]+", o.lower())
        first = next((w for w in words if w not in ("students", "learners", "will", "be", "able", "to", "the", "student", "learner")), "")
        level = VERB.get(first)
        vague = any(v in o.lower() for v in VAGUE)
        verbs = [w for w in words if w in VERB]
        issues = []
        if vague:
            issues.append("Uses a verb that cannot be observed (for example understand or know). Faculty may choose a measurable verb.")
        if not level:
            issues.append("Does not start with an observable verb.")
        if len(set(verbs)) > 2:
            issues.append("Asks for several performances; consider one outcome per performance.")
        po = [j + 1 for j, p in enumerate(program_outcomes) if p.strip() and _tok(p) & _tok(o)]
        tags = [(sid, nm, lc) for sid, nm, lc, forms in names if any(f in o.lower() for f in forms)]
        out.append(
            {"n": i, "text": o, "verb": first, "bloom": level or "Unclear", "measurable": bool(level) and not vague, "issues": issues, "program_outcomes": po, "skills": tags}
        )
    return out
