"""Server-drawn SVG charts. Every chart has role="img", an aria-label that states the finding, and a pattern or shape
as well as color, so nothing depends on color alone. Magic purple and its shades only."""

from __future__ import annotations

from html import escape

from markupsafe import Markup

P, P6, P5, LAV, P1, INK, GRAY, TXT, SUB = "#4404BF", "#6B3FD9", "#9373EA", "#D2C1FF", "#ECE5FF", "#2F0A86", "#D9D6E2", "#1A1A22", "#5C5C66"
FAIL_PAT = (
    f'<pattern id="{{id}}" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)">'
    f'<rect width="6" height="6" fill="{P1}"/><line x1="0" y1="0" x2="0" y2="6" stroke="{P6}" stroke-width="2.5"/></pattern>'
)


def _e(s) -> str:
    return escape(str(s), quote=True)


def weekly(weeks: list[dict], learners: int, target_pct: float, highlight: int | None = None) -> Markup:
    if not weeks or not learners:
        return Markup('<p class="muted">No knowledge check results yet.</p>')
    n = len(weeks)
    bw = max(26, min(48, int(560 / n) - 18))
    gap = max(14, int((600 - n * bw) / max(1, n)))
    W = 60 + n * (bw + gap)
    base, H = 200, 236
    sc = 170 / learners
    low = min(weeks, key=lambda w: w["passed"])
    label = f"Course by Course results for {learners} learners. Lowest pass rate in Course {low['week']}: {low['pass_pct']} percent passed, {low['failed']} failed, {low['not_attempted']} not attempted."
    g = [f'<svg class="chart" style="max-width:{W}px" viewBox="0 0 {W} {H}" role="img" aria-label="{_e(label)}"><defs>{FAIL_PAT.replace("{id}", "wfail")}</defs>']
    for frac in (0, 0.25, 0.5, 0.75, 1):
        y = base - learners * frac * sc
        g.append(
            f'<line x1="40" x2="{W - 6}" y1="{y:.1f}" y2="{y:.1f}" stroke="#EFEDF3"/><text x="34" y="{y + 4:.1f}" font-size="12" text-anchor="end" fill="{SUB}">{round(learners * frac)}</text>'
        )
    ty = base - learners * target_pct / 100 * sc
    g.append(f'<line x1="40" x2="{W - 6}" y1="{ty:.1f}" y2="{ty:.1f}" stroke="{TXT}" stroke-width="1.5" stroke-dasharray="5 4"/>')
    for i, w in enumerate(weeks):
        x = 54 + i * (bw + gap)
        y1 = base - w["passed"] * sc
        y2 = y1 - w["failed"] * sc
        y3 = y2 - w["not_attempted"] * sc
        hl = highlight == w["week"]
        g.append(
            f'<rect x="{x}" y="{y1:.1f}" width="{bw}" height="{w["passed"] * sc:.1f}" fill="{P}"/>'
            f'<rect x="{x}" y="{y2:.1f}" width="{bw}" height="{w["failed"] * sc:.1f}" fill="url(#wfail)"/>'
            f'<rect x="{x}" y="{y3:.1f}" width="{bw}" height="{w["not_attempted"] * sc:.1f}" fill="{GRAY}"/>'
        )
        g.append(
            f'<text x="{x + bw / 2}" y="{y3 - 6:.1f}" font-size="12.5" text-anchor="middle" font-weight="{600 if hl else 400}" fill="{TXT if hl else SUB}">{round(w["pass_pct"])}%</text>'
        )
        g.append(
            f'<text x="{x + bw / 2}" y="{base + 17}" font-size="12" text-anchor="middle" font-weight="{600 if hl else 400}" fill="{TXT if hl else SUB}">Course {w["week"]}</text>'
        )
        if hl:
            g.append(f'<rect x="{x - 5}" y="{y3 - 20:.1f}" width="{bw + 10}" height="{base - y3 + 28:.1f}" fill="none" stroke="{INK}" stroke-width="2" rx="6"/>')
    g.append("</svg>")
    return Markup("".join(g))  # noqa: S704 every text value above passes through _e()


def path_map(nodes: list[dict], courses: list[dict], active: list[int], selected: str | None, href: str) -> Markup:
    """Every Module (circle) and knowledge check (square) as a node, by week, shaded by health; a line of learners still active."""
    cols = len(courses) or 1
    colw = max(90, min(130, int(860 / cols)))
    W = 40 + cols * colw
    by = {}
    for nd in nodes:
        by.setdefault(nd["course_id"], []).append(nd)
    rows = max((len(v) for v in by.values()), default=1)
    H = 150 + rows * 40 + 20
    cx = lambda i: 30 + i * colw + colw / 2 - 20
    issues = [nd["id"] for nd in nodes if nd["health"] == "issue"]
    label = f"Learning path with {len(nodes)} nodes across {cols} weeks. " + (f"Likely content issues at {', '.join(issues)}." if issues else "No likely content issues.")
    g = [f'<svg class="chart" style="max-width:{W}px" viewBox="0 0 {W} {H}" role="img" aria-label="{_e(label)}">']
    if active:
        lo, hi = min(active + [0]), max(active + [1])
        span = max(1, hi - lo)
        ys = [96 - (v - lo) / span * 60 for v in active]
        pts = " ".join(f"{cx(i):.0f},{y:.1f}" for i, y in enumerate(ys))
        g.append(f'<text x="0" y="14" font-size="12" fill="{SUB}">Learners still active</text><polyline points="{pts}" fill="none" stroke="{P}" stroke-width="2"/>')
        for i, (v, y) in enumerate(zip(active, ys, strict=False)):
            g.append(f'<circle cx="{cx(i):.0f}" cy="{y:.1f}" r="3" fill="{P}"/><text x="{cx(i):.0f}" y="{y - 8:.1f}" font-size="12" text-anchor="middle" fill="{TXT}">{v}</text>')
    g.append(f'<line x1="0" x2="{W}" y1="108" y2="108" stroke="#EFEDF3"/>')
    for i, c in enumerate(courses):
        g.append(f'<text x="{cx(i):.0f}" y="130" font-size="12" font-weight="600" text-anchor="middle" fill="{TXT}">Course {i + 1}</text>')
        for j, nd in enumerate(by.get(c["course_id"], [])):
            x, y = cx(i), 158 + j * 40
            h = nd["health"]
            fill = {"issue": INK, "watch": P5, "learner": "#FFFFFF"}.get(h, P1)
            stroke = {"issue": "none", "watch": "none", "learner": GRAY}.get(h, P6)
            dash = ' stroke-dasharray="3 2"' if h == "learner" else ""
            sw = 2 if h == "learner" else 1.5
            title = f"{nd['id']} {nd['title']}: " + ({"issue": "likely content issue", "watch": "watch", "learner": "learner-driven"}.get(h, "healthy"))
            g.append(f'<a href="{href}{_e(nd["id"])}" aria-label="{_e(title)}"><title>{_e(title)}</title>')
            if nd["id"] == selected:
                g.append(f'<circle cx="{x:.0f}" cy="{y}" r="18" fill="none" stroke="{TXT}" stroke-width="2"/>')
            if h == "issue":
                g.append(f'<circle cx="{x:.0f}" cy="{y}" r="15" fill="none" stroke="{LAV}" stroke-width="3"/>')
            if nd["kind"] == "module":
                g.append(f'<circle cx="{x:.0f}" cy="{y}" r="11" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash}/>')
            else:
                g.append(f'<rect x="{x - 11:.0f}" y="{y - 11}" width="22" height="22" rx="4" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash}/>')
            flag = h != "ok"
            g.append(f'<text x="{x + 22:.0f}" y="{y + 4}" font-size="11.5" font-weight="{600 if flag else 400}" fill="{TXT if flag else SUB}">{_e(nd["id"])}</text></a>')
    g.append("</svg>")
    return Markup("".join(g))  # noqa: S704 every text value above passes through _e()


def knowledge_graph(graph: dict, note: str = "") -> Markup:
    """A learner's skills by competency with prerequisite arrows. States: mastered, developing, not yet, too little evidence, not started."""
    comps = [c for c in graph["competencies"] if c["skills"]]
    if not comps:
        return Markup('<p class="muted">No skills to show yet.</p>')
    BW, BH, CW, RH = 170, 52, 192, 72
    rows = max(len(c["skills"]) for c in comps)
    W = 16 + len(comps) * CW
    H = 40 + rows * RH + (44 if note else 8)
    pos = {}
    for i, c in enumerate(comps):
        for j, n in enumerate(c["skills"]):
            pos[n["skill_id"]] = (16 + i * CW, 34 + j * RH)
    STY = {
        "mastered": (P, "none", "#FFFFFF", "#E5DBFF", "Mastered"),
        "developing": (P1, P6, TXT, SUB, "Developing"),
        "not yet": ("#FFFFFF", P, TXT, SUB, "Not yet"),
        "too little evidence": ("#F8F7FA", GRAY, "#3B3846", SUB, "Too little evidence"),
        "not started": ("#F8F7FA", GRAY, "#3B3846", SUB, "Not started"),
    }
    counts = graph.get("counts") or {}
    label = "Knowledge graph. " + ", ".join(f"{k}: {v}" for k, v in counts.items()) + (f". Weakest prerequisite: {graph.get('weakest')}." if graph.get("weakest") else "")
    g = [
        f'<svg class="chart" style="max-width:{W}px" viewBox="0 0 {W} {H}" role="img" aria-label="{_e(label)}"><defs><marker id="kga" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{SUB}"/></marker></defs>'
    ]
    for i, c in enumerate(comps):
        nm = c["name"] if len(c["name"]) < 28 else c["name"][:26] + "..."
        g.append(f'<text x="{16 + i * CW}" y="18" font-size="12" font-weight="600" fill="{SUB}">{_e(nm)}</text>')
    for a, b in graph.get("prereqs", []):
        if a not in pos or b not in pos:
            continue
        (ax, ay), (bx, by) = pos[a], pos[b]
        if ax == bx:
            g.append(f'<path d="M{ax + BW / 2} {ay + BH}L{bx + BW / 2} {by - 2}" stroke="{SUB}" stroke-width="1.2" fill="none" marker-end="url(#kga)"/>')
        else:
            x1, y1, x2, y2 = ax + BW, ay + BH / 2, bx, by + BH / 2
            mx = (x1 + x2) / 2
            g.append(f'<path d="M{x1} {y1}C{mx} {y1} {mx} {y2} {x2 - 2} {y2}" stroke="{SUB}" stroke-width="1.2" fill="none" marker-end="url(#kga)"/>')
    for c in comps:
        for n in c["skills"]:
            x, y = pos[n["skill_id"]]
            fill, stroke, fg, fg2, word = STY.get(n["state"], STY["not started"])
            dash = ' stroke-dasharray="4 3"' if n["state"] == "not yet" else ""
            if n["skill_id"] == graph.get("weakest"):
                g.append(f'<rect x="{x - 4}" y="{y - 4}" width="{BW + 8}" height="{BH + 8}" rx="11" fill="none" stroke="{TXT}" stroke-width="2"/>')
            nm = n["name"] if len(n["name"]) < 22 else n["name"][:20] + "..."
            ev = f"{n['correct']} of {n['total']}" if n["total"] else (f"Course {n['week']}" if n.get("week") else "Not taught yet")
            g.append(
                f'<rect x="{x}" y="{y}" width="{BW}" height="{BH}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="{2 if n["state"] == "not yet" else 1.5}"{dash}/>'
                f'<text x="{x + 11}" y="{y + 21}" font-size="12.5" font-weight="600" fill="{fg}">{_e(nm)}</text>'
                f'<text x="{x + 11}" y="{y + 38}" font-size="11.5" fill="{fg2}">{word} | {_e(ev)}</text>'
            )
    if note:
        g.append(f'<text x="16" y="{H - 14}" font-size="11.5" fill="{TXT}" font-weight="600">{_e(note)}</text>')
    g.append("</svg>")
    return Markup("".join(g))  # noqa: S704 every text value above passes through _e()


def scores(mine: list, cohort: list | None, label: str, pass_mark: int = 70) -> Markup:
    n = len(mine)
    if not n:
        return Markup('<p class="muted">No scores yet.</p>')
    W, base = 60 + n * 80, 140
    g = [f'<svg class="chart" style="max-width:{W}px" viewBox="0 0 {W} 170" role="img" aria-label="{_e(label)}"><defs>{FAIL_PAT.replace("{id}", "sfail")}</defs>']
    for v in (0, 50, 100):
        y = base - v * 1.1
        g.append(f'<line x1="34" x2="{W - 6}" y1="{y}" y2="{y}" stroke="#EFEDF3"/><text x="28" y="{y + 4}" font-size="11.5" text-anchor="end" fill="{SUB}">{v}</text>')
    py = base - pass_mark * 1.1
    g.append(f'<line x1="34" x2="{W - 6}" y1="{py}" y2="{py}" stroke="{TXT}" stroke-dasharray="4 3"/>')
    for i, v in enumerate(mine):
        x = 52 + i * 80
        if v is not None:
            g.append(
                f'<rect x="{x}" y="{base - v * 1.1}" width="30" height="{v * 1.1}" fill="{P if v >= pass_mark else "url(#sfail)"}" rx="3"/>'
                f'<text x="{x + 15}" y="{base - v * 1.1 - 6}" font-size="12" text-anchor="middle" fill="{TXT}">{v}</text>'
            )
        if cohort and i < len(cohort) and cohort[i] is not None:
            g.append(f'<circle cx="{x + 46}" cy="{base - cohort[i] * 1.1}" r="4" fill="#fff" stroke="{TXT}" stroke-width="1.5"/>')
        g.append(f'<text x="{x + 22}" y="158" font-size="11.5" text-anchor="middle" fill="{SUB}">Course {i + 1}</text>')
    g.append("</svg>")
    return Markup("".join(g))  # noqa: S704 every text value above passes through _e()


def spark(vals: list[float], target: float = 70) -> Markup:
    vals = [v for v in vals if v is not None]
    if not vals:
        return Markup('<span class="muted">No data</span>')
    lo = min(vals + [target]) - 5
    hi = max(vals + [target]) + 5
    y = lambda v: 38 - (v - lo) / (hi - lo) * 32
    step = 130 / max(1, len(vals) - 1)
    pts = " ".join(f"{6 + i * step:.0f},{y(v):.1f}" for i, v in enumerate(vals))
    svg = (
        f'<svg class="spark" width="150" height="44" viewBox="0 0 150 44" preserveAspectRatio="none" role="img" aria-label="Trend, latest {vals[-1]} percent against {target} percent">'
        f'<line x1="0" x2="150" y1="{y(target):.1f}" y2="{y(target):.1f}" stroke="{TXT}" stroke-dasharray="3 3"/>'
        f'<polyline points="{pts}" fill="none" stroke="{P}" stroke-width="2"/><circle cx="{6 + (len(vals) - 1) * step:.0f}" cy="{y(vals[-1]):.1f}" r="3" fill="{P}"/></svg>'
    )
    return Markup(svg)  # noqa: S704 numbers only
