"""Two-way conversion between structured asset content and the shared document people edit.

Module document shape:
  <h2>Screen heading</h2> <p>Text with citations like [SRC-EXAM]</p> <img alt="..."> ...
  <h3>Practice</h3><ul><li>prompt</li></ul>
  <h3>Summary</h3><p>...</p>
Performance task document shape:
  <h3>Task</h3><p>prompt</p>  <h3>Steps</h3><ol><li>..</li></ol>  <h3>Rubric</h3><ul><li>criterion | level | level</li></ul>
Knowledge checks and practice exams are edited as a grid (one row per item), not as a document.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

CITE = re.compile(r"\[(SRC-[A-Z0-9-]+)\]")


def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def module_to_html(c: dict) -> str:
    out = []
    for sc in c.get("screens", []) or []:
        out.append(f"<h2>{esc(sc.get('heading'))}</h2>")
        for b in sc.get("blocks", []) or []:
            cites = "".join(f" [{x}]" for x in b.get("citations", []) if f"[{x}]" not in (b.get("text") or ""))
            out.append(f"<p>{esc(b.get('text'))}{esc(cites)}</p>")
        md = sc.get("media")
        if md:
            alt = md.get("alt") or ""
            out.append(f'<img src="{_placeholder(alt)}" alt="{esc(alt)}">')
    if c.get("practice"):
        out.append("<h3>Practice</h3><ul>" + "".join(f"<li><p>{esc(p.get('prompt'))}</p></li>" for p in c["practice"]) + "</ul>")
    if c.get("reading"):
        out.append("<h3>Offline reading</h3><ul>" + "".join(f"<li><p>{esc(r)}</p></li>" for r in c["reading"]) + "</ul>")
    if c.get("summary"):
        out.append(f"<h3>Summary</h3><p>{esc(c['summary'])}</p>")
    return "".join(out) or "<h2>New screen</h2><p></p>"


def _level_text(x) -> str:
    """A rubric level as text: a plain label, or a level record with a name and a descriptor."""
    if isinstance(x, dict):
        name = x.get("level") or x.get("name") or x.get("label") or ""
        desc = x.get("descriptor") or x.get("description") or x.get("text") or ""
        pts = x.get("points")
        head = f"{name} ({pts})" if name and pts is not None else str(name)
        return f"{head}: {desc}" if head and desc else (head or str(desc))
    return str(x)


def perf_to_html(c: dict) -> str:
    out = [f"<h3>Task</h3><p>{esc(c.get('prompt'))}</p>"]
    if c.get("objectives_text"):
        out.append(f"<p>{esc(c['objectives_text'])}</p>")
    out.append("<h3>Steps</h3><ol>" + "".join(f"<li><p>{esc(s.get('text') or s.get('step_text') or '') if isinstance(s, dict) else esc(s)}</p></li>" for s in c.get("steps", []) or []) + "</ol>")
    out.append("<h3>Rubric</h3><ul>" + "".join(f"<li><p>{esc(r.get('criterion'))} | {esc(' | '.join(_level_text(x) for x in (r.get('levels') or [])))}</p></li>" for r in c.get("rubric", []) or []) + "</ul>")
    if c.get("auto_grade"):
        out.append(f"<h3>Grading</h3><p>{esc(c['auto_grade'])}</p>")
    return "".join(out)


def _parts(alt: str) -> list[str]:
    t = re.sub(r"^(?:[A-Za-z-]+[- ]part\s+)?(?:diagram|illustration|image|animation|video|graphic|infographic|chart)\s*(?:showing|of|:|\.)\s*", "", (alt or "").strip(), flags=re.I)
    t = t.split(". ")[0].rstrip(".")
    if ":" in t and t.index(":") < 60:
        t = t.split(":", 1)[1]
        parts = [x.strip() for x in re.split(r",\s*(?:and\s+|then\s+)?|;\s*", t) if x.strip()]
        if len(parts) >= 2:
            parts = [re.sub(r"^(?:a|an|the)\s+", "", x, flags=re.I) for x in parts][:4]
            return [x[:1].upper() + x[1:] for x in parts]
    parts = [x.strip(" ,;:") for x in re.split(r"\s*(?:,?\s*then\s+|,?\s*feeds?\s+into\s+|,?\s*flows?\s+(?:in)?to\s+|\s+leads?\s+to\s+|\s*->\s*|\s*\u2192\s*|,\s*which\s+|;\s*)", t) if x.strip(" ,;:")]
    if len(parts) < 2:
        parts = [x.strip() for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", t) if x.strip()]
    parts = [re.sub(r"^(?:a|an|the)\s+", "", x, flags=re.I) for x in parts][:4]
    return [x[:1].upper() + x[1:] for x in parts] or [t[:40] or "Diagram"]


def _wrap(x: str, n: int = 20) -> list[str]:
    words, lines, cur = x.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    if len(lines) > 3:
        lines = lines[:3]
        lines[-1] = lines[-1][: n - 1] + "\u2026"
    return lines


def diagram_svg(alt: str, width: int = 640) -> str:
    """A flow diagram drawn from the media brief: each stage a box, arrows between them (Magic purple)."""
    parts = _parts(alt)
    n = len(parts)
    gap, h = 34, 120
    bw = (width - 40 - gap * (n - 1)) / n
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {h + 40}" width="{width}" height="{h + 40}" role="img" aria-label="{html.escape(alt or "", quote=True)}">',
           f'<rect width="{width}" height="{h + 40}" rx="12" fill="#FFFFFF" stroke="#E7E6E6"/>',
           '<defs><marker id="ah" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#4404BF"/></marker></defs>']
    for i, ptxt in enumerate(parts):
        x = 20 + i * (bw + gap)
        fill = ["#F3EEFF", "#D2C1FF", "#F3EEFF", "#D2C1FF"][i % 4]
        out.append(f'<rect x="{x:.0f}" y="30" width="{bw:.0f}" height="{h - 20}" rx="10" fill="{fill}" stroke="#4404BF" stroke-width="1.5"/>')
        out.append(f'<circle cx="{x + 18:.0f}" cy="48" r="10" fill="#4404BF"/><text x="{x + 18:.0f}" y="52" text-anchor="middle" font-family="Poppins,Arial,sans-serif" font-size="11" fill="#FFFFFF">{i + 1}</text>')
        lines = _wrap(re.sub(r"[<&>\"]", "", ptxt), max(12, int(bw / 8.2)))
        y0 = 30 + (h - 20) / 2 - (len(lines) - 1) * 9 + 6
        for j, ln in enumerate(lines):
            out.append(f'<text x="{x + bw / 2:.0f}" y="{y0 + j * 18:.0f}" text-anchor="middle" font-family="Poppins,Arial,sans-serif" font-size="13" fill="#1A1A1A">{ln}</text>')
        if i < n - 1:
            out.append(f'<line x1="{x + bw + 4:.0f}" y1="{30 + (h - 20) / 2:.0f}" x2="{x + bw + gap - 6:.0f}" y2="{30 + (h - 20) / 2:.0f}" stroke="#4404BF" stroke-width="2" marker-end="url(#ah)"/>')
    out.append("</svg>")
    return "".join(out)


def _placeholder(alt: str) -> str:
    import base64

    return "data:image/svg+xml;base64," + base64.b64encode(diagram_svg(alt).encode()).decode()


class _Walker(HTMLParser):
    """Flattens the editor HTML into a list of (kind, text, attrs) blocks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.stack, self.buf, self.list_kind = [], [], [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("h1", "h2", "h3", "h4", "p", "li", "blockquote"):
            self._flush()
            self.stack.append(tag)
        if tag in ("ul", "ol"):
            self._flush()
            self.list_kind = tag
        if tag == "img":
            self._flush()
            self.blocks.append(("img", "", {"alt": a.get("alt", ""), "src": a.get("src", "")}))
        if tag == "br":
            self.buf.append(" ")

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3", "h4", "p", "li", "blockquote"):
            kind = tag
            if tag == "p" and "li" in self.stack[:-1]:
                kind = "li"
            self._flush(kind if tag != "li" else None)
            if self.stack and self.stack[-1] == tag:
                self.stack.pop()
        if tag in ("ul", "ol"):
            self.list_kind = None

    def handle_data(self, d):
        self.buf.append(d)

    def _flush(self, kind=None):
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if text and kind:
            k = "li" if kind == "li" or (kind == "p" and "li" in self.stack) else kind
            self.blocks.append((k, text, {"list": self.list_kind}))


def _blocks(h: str):
    w = _Walker()
    w.feed(h or "")
    w._flush("p")
    return w.blocks


def html_to_module(h: str, base: dict | None = None) -> dict:
    base = dict(base or {})
    screens, practice, summary, mode, reading = [], [], "", "screen", []
    cur = None
    for kind, text, attrs in _blocks(h):
        if kind == "h2":
            cur = {"heading": text, "blocks": [], "media": None}
            screens.append(cur)
            mode = "screen"
            continue
        if kind == "h3":
            low = text.lower()
            mode = "practice" if low.startswith("practice") else ("summary" if low.startswith("summary") else ("reading" if low.startswith(("offline", "reading")) else "screen"))
            if mode == "screen":
                if cur is None:
                    cur = {"heading": text, "blocks": [], "media": None}
                    screens.append(cur)
                else:
                    cur["blocks"].append({"text": text, "citations": [], "subheading": True})
            continue
        if mode == "practice" and kind in ("li", "p"):
            practice.append({"prompt": text, "skill_id": "", "feedback": ""})
            continue
        if mode == "reading" and kind in ("li", "p"):
            reading.append(text)
            continue
        if mode == "summary" and kind in ("p", "li"):
            summary = (summary + " " + text).strip()
            continue
        if cur is None:
            cur = {"heading": "Introduction", "blocks": [], "media": None}
            screens.append(cur)
        if kind == "img":
            cur["media"] = {"type": "diagram", "alt": attrs.get("alt", "")}
        else:
            cites = CITE.findall(text)
            clean = re.sub(r"\s+", " ", CITE.sub("", text)).strip()
            cur["blocks"].append({"text": clean, "citations": cites, "list": attrs.get("list")})
    base.update({"screens": screens, "practice": practice, "summary": summary, "reading": reading})
    return base


def html_to_perf(h: str, base: dict | None = None) -> dict:
    base = dict(base or {})
    section, prompt, steps, rubric, grading, extra = "task", [], [], [], "", []
    for kind, text, _attrs in _blocks(h):
        if kind in ("h2", "h3"):
            low = text.lower()
            section = "steps" if "step" in low else "rubric" if "rubric" in low else "grading" if "grad" in low else "task"
            continue
        if section == "task":
            (prompt if not prompt else extra).append(text)
        elif section == "steps":
            steps.append(text)
        elif section == "rubric":
            parts = [x.strip() for x in text.split("|")]
            sid = re.search(r"\b(S\d+\.\d+)\b", parts[0])
            rubric.append({"criterion": parts[0], "levels": parts[1:] or ["Not demonstrated", "Developing", "Meets", "Exceeds"], "skill_id": sid.group(1) if sid else ""})
        else:
            grading = (grading + " " + text).strip()
    base.update(
        {
            "prompt": " ".join(prompt),
            "objectives_text": " ".join(extra) or base.get("objectives_text", ""),
            "steps": steps,
            "rubric": rubric,
            "auto_grade": grading or base.get("auto_grade", ""),
            "kind": "performance",
        }
    )
    return base


ITEM_COLS = ["item_id", "skill_id", "objective_id", "stem", "A", "B", "C", "D", "key", "rationale"]


def items_to_rows(c: dict) -> list[dict]:
    rows = []
    for it in c.get("items", []) or []:
        r = {
            "_id": it.get("item_id"),
            "item_id": it.get("item_id"),
            "skill_id": it.get("skill_id", ""),
            "objective_id": it.get("objective_id", ""),
            "stem": it.get("stem", ""),
            "key": it.get("key") or next((o["id"] for o in it.get("options", []) if o.get("correct")), "A"),
        }
        why = []
        for o in it.get("options", []):
            r[o["id"]] = o.get("text", "")
            if o.get("rationale"):
                why.append(f"{o['id']}: {o['rationale']}")
        r["rationale"] = " || ".join(why)
        rows.append(r)
    return rows


def rows_to_items(rows: list[dict], base: dict | None, ref_id: str) -> dict:
    base = dict(base or {})
    items = []
    for i, r in enumerate(rows):
        if not str(r.get("stem", "")).strip():
            continue
        why = {}
        for part in str(r.get("rationale", "")).split("||"):
            m = re.match(r"\s*([ABCD])\s*:\s*(.*)", part)
            if m:
                why[m.group(1)] = m.group(2).strip()
        key = str(r.get("key") or "A").strip().upper()[:1] or "A"
        opts = [{"id": L, "text": str(r.get(L, "")).strip(), "correct": key == L, "rationale": why.get(L, "")} for L in "ABCD" if str(r.get(L, "")).strip()]
        items.append(
            {
                "item_id": r.get("item_id") or f"{ref_id}-I{i + 1:02d}",
                "stem": str(r["stem"]).strip(),
                "options": opts,
                "key": key,
                "skill_id": str(r.get("skill_id", "")).strip(),
                "objective_id": str(r.get("objective_id", "")).strip(),
            }
        )
    base.update({"items": items, "kind": "items"})
    return base
