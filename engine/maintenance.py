"""The maintenance cycle on one page: what is scheduled, how much of the update allowance is used, whether each fix
worked (signal before and after), and which other Programs a change touches through linked reuse."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from .db import Program, list_records
from .spec import get_spec

ALLOWANCE_HOURS = 40  # content maintenance allowance per Program per year (recurring services assumption)
EST_HOURS = {"routine": 2, "material": 8}  # planning estimates when a ticket has no logged hours


def _next_quarter(d: dt.date) -> dt.date:
    for m in (1, 4, 7, 10):
        q = dt.date(d.year, m, 1)
        if q > d:
            return q
    return dt.date(d.year + 1, 1, 1)


def _next_month(d: dt.date) -> dt.date:
    return dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _signal(metrics: dict, target: str) -> str | None:
    if not metrics or not target:
        return None
    if target.startswith("M-"):
        m = next((x for x in metrics.get("modules", []) if x["asset"] == target), None)
        return f"drop-off {m['dropoff_pct']}%, time {m['time_ratio']}x" if m else None
    if target.startswith("A-"):
        a = next((x for x in metrics.get("assessments", []) if x["asset"] == target), None)
        return f"pass rate {a['pass_rate_pct']}%" if a else None
    return None


def cycle(s, pid: int) -> dict:
    p = s.get(Program, pid)
    sp = get_spec(s, pid)
    today = dt.date.today()
    start = dt.date.fromisoformat(sp["task_order"]["start_date"])
    launch = start + dt.timedelta(weeks=12)
    weeks = int(sp["program"]["duration_weeks"])
    cohorts = []
    c0 = launch
    while len(cohorts) < 4:
        end = c0 + dt.timedelta(weeks=weeks)
        cohorts.append({"start": c0, "end": end, "window_end": c0 + dt.timedelta(weeks=round(weeks * 1.5)), "live": c0 <= today <= end})
        c0 = end + dt.timedelta(weeks=1)
    live = next((c for c in cohorts if c["live"]), None)
    base = max(today, launch)  # recurring services start at launch, not before the engagement
    events = [
        {"date": _next_month(base), "what": "Monthly performance and service-level report", "kind": "report"},
        {"date": _next_quarter(base), "what": "Quarterly content review and Lightcast refresh", "kind": "review"},
        {"date": _next_quarter(base) + dt.timedelta(days=14), "what": "Continuous Improvement Plan to the client", "kind": "report"},
    ]
    for c in cohorts:
        if c["start"] >= today:
            events.append({"date": c["start"], "what": f"Cohort starts (material changes frozen until {c['end'].isoformat()})", "kind": "freeze"})
    events.sort(key=lambda e: e["date"])
    tickets = [t.data for t in list_records(s, pid, "ticket")]
    metrics = {}
    for r in list_records(s, pid, "metrics"):
        metrics[r.key] = r.data
    rels = sorted(metrics, key=lambda v: [int(x) for x in v.split(".")])
    latest = metrics[rels[-1]] if rels else {}
    used, rows, revised = 0.0, [], {}
    for t in sorted(tickets, key=lambda t: t["ticket_id"]):
        decided = t["status"] not in ("proposed", "rejected")
        key = (t.get("target_asset") or t["ticket_id"], t.get("release"))
        shared = decided and not t.get("hours") and key in revised  # tickets on one asset in one release ship as one revision
        hrs = 0.0 if shared else float(t.get("hours") or (EST_HOURS.get(t.get("change_class") or "routine", 2) if decided else 0))
        if decided and key not in revised:
            revised[key] = t["ticket_id"]
        used += hrs
        before = _signal(metrics.get(t.get("release", ""), {}), t.get("target_asset"))
        after = _signal(latest, t.get("target_asset")) if str(t["status"]).startswith("released") else None
        worked = None
        if before and after and t.get("target_asset", "").startswith("M-"):
            try:
                b = float(before.split("drop-off ")[1].split("%")[0])
                a = float(after.split("drop-off ")[1].split("%")[0])
                worked = a < b
            except (IndexError, ValueError):
                worked = None
        rows.append(
            {
                "id": t["ticket_id"],
                "signal": t["signal"],
                "target": t.get("target_asset"),
                "class": t.get("change_class"),
                "status": t["status"],
                "hours": hrs,
                "shared_with": revised.get(key) if shared else None,
                "logged": bool(t.get("hours")),
                "before": before,
                "after": after,
                "worked": worked,
            }
        )
    # other Programs that link to this Program's content
    linked = []
    for q in s.execute(select(Program).where(Program.id != pid)).scalars():
        for r in list_records(s, q.id, "reuse"):
            if r.data.get("source_program") == pid:
                linked.append({"program": q.name, "program_id": q.id, "target": r.data["target"], "source_asset": r.data["source_asset"], "mode": r.data["mode"]})
    return {
        "events": events[:8],
        "cohorts": cohorts,
        "live": live,
        "allowance": ALLOWANCE_HOURS,
        "used": round(used, 1),
        "remaining": round(ALLOWANCE_HOURS - used, 1),
        "rows": rows,
        "linked": linked,
        "release": p.release_version,
    }
