"""Load the showcase: the sample Cybersecurity Operations Foundations Program (5 Courses, about 50 learner hours over
10 weeks at 5 hours a week) run end to end, with live Lightcast skill IDs and live Claude drafting when both are
configured. Every gate is decided by a sample reviewer named by role, employers validate the task list, QA sampling is scored
on the six criteria, the first cohort raises tickets, approved fixes ship as release 1.1, and the remaining tickets
are decided. The Lightcast refresh runs once so the refresh record is real.

Usage (hosting shell or locally):  python -m engine.demo_data             load or resume the showcase
                                   python -m engine.demo_data --mock      same on the built-in templates (no API calls)
                                   python -m engine.demo_data --status    list Programs, their release and visibility
                                   python -m engine.demo_data --archive 3 4 | --unarchive 3
                                   (archive hides a Program from lists; nothing is deleted)
Safe to run twice: the showcase Program is resumed, not duplicated. Other Programs are never changed unless named."""

from __future__ import annotations

import argparse
import json
import sys
import time

from sqlalchemy import select

from . import config, demo
from .db import Gate, Job, Program, get_record, init_db, list_records, locked, log, session
from .orchestrator import advance, decide_gate, decide_ticket
from .programs import create_program, sample_brief
from .queue import enqueue, finish

SHOWCASE_KEY = "cyber"
NAME = "Cybersecurity Operations Foundations (Security+ aligned)"

# The role that decides each gate in the operating model; screens show the role only, marked (sample).
PERSONAS = {
    "client": "Client Program Lead",
    "sponsor": "Client Program Sponsor",
    "lxa": "Magic Learning Experience Architect",
    "id": "Magic Instructional Designer",
    "qa": "Magic Content Quality Owner",
    "sme1": "Magic SME, security operations",
    "sme2": "Magic SME, identity and governance",
    "sme3": "Magic SME, second-SME accuracy review",
    "a11y": "Magic Accessibility Specialist",
    "editor": "Magic Editor",
    "id_a11y": "Magic Instructional Designer with Accessibility Lead",
    "pm": "Magic Project Manager",
}
EMPLOYERS = [
    ("Employer panel A: regional bank security operations center", "Tasks match our Tier 1 analyst role."),
    ("Employer panel B: state agency information security office", "Tasks match entry-level analyst duties; keep the incident report task."),
    ("Employer panel C: managed security services provider", "Tasks match our SOC onboarding checklist."),
]


def who(key: str) -> str:
    """Role-only label: the sample run names no person, real or invented."""
    return f"{PERSONAS[key]} (sample)"


def _gate_decider(key: str, kind: str) -> tuple[str, str]:
    if kind == "validation":
        g = key.rsplit(":g", 1)[-1] if ":g" in key else ""
        by = {"1": "sme1", "2": "id", "3": "a11y", "4": "id_a11y", "5": "editor"}.get(g, "qa")  # owners as in VALIDATION_GATES
        return who(by), "Findings reviewed; no blocking issues."
    if key == "client.launch":
        return who("sponsor"), "Approved: launch readiness report accepted."
    if key.startswith("client."):
        return who("client"), {
            "client.skills_map": "Approved: skills map reviewed against the Statement of Work and the employer panel input.",
            "client.blueprint": "Approved: Blueprint, assessment plan and seat time accepted.",
            "client.prototype": "Approved: prototype Module accepted as the pattern for the rest.",
        }.get(key, "Approved at the client gate.")
    if key == "magic.employers":
        return who("lxa"), "Approved: three employer panels validated every task."
    if key == "magic.outline":
        return who("id"), "Approved: Module outlines match the Blueprint."
    return who("lxa"), "Approved at the Magic gate."


def decide_pending(pid: int) -> int:
    """Decide every pending gate as the role that owns it. Validation gates with critical or high findings go back
    to the workers for revision, the same rule a real reviewer follows."""
    n = 0
    with session() as s:
        gates = [(g.gate_key, g.kind, g.evidence) for g in s.execute(select(Gate).where(Gate.program_id == pid, Gate.status == "pending")).scalars()]
    for key, kind, ev in gates:
        by, note = _gate_decider(key, kind)
        if kind == "validation":
            blocking = [f for f in (ev or {}).get("findings", []) if f["severity"] in ("critical", "high")]
            rev = int(key.split(":r")[1].split(":")[0]) if ":r" in key else 1
            if blocking and rev >= 3:  # two revision rounds already: the reviewer decides rather than looping
                err = decide_gate(
                    pid, key, "approve", by, "Finding reviewed after two revision rounds; accepted with a documented decision and tracked for the next release.", force=True
                )
            elif blocking:
                err = decide_gate(pid, key, "return", by, "Fix: " + "; ".join(f["message"] for f in blocking))
            else:
                err = decide_gate(pid, key, "approve", by, note, force=True)
        else:
            if key == "magic.employers":
                _employers(pid)
            err = decide_gate(pid, key, "approve", by, note, force=True)
        n += not err
    return n


def _employers(pid: int) -> None:
    """Name the employer panels on the skills map and record their validation of every task."""
    from . import methodology
    from .method import save, stamp
    from .method.noncredit import tasks
    from .method.shared import Program as MP

    with locked(pid) as s:
        r = get_record(s, pid, "skills_map")
        if r is None:
            return
        d = dict(r.data)
        d["employers"] = [e for e, _ in EMPLOYERS]
        r.data = d
        P = MP(s, pid, methodology.for_program(s, pid))
        tl = tasks(P)
        duties = json.loads(json.dumps(tl["duties"]))
        for du in duties:
            for t in du["tasks"]:
                have = {v["employer"] for v in t.get("validations", [])}
                for emp, note in EMPLOYERS:
                    if emp not in have:
                        t.setdefault("validations", []).append({"employer": emp, "decision": "validated", "note": note, **stamp(who("lxa"), "Magic")})
        n = sum(len(du["tasks"]) for du in duties)
        save(
            s, pid, "task_list", {"duties": duties, "origin": tl["origin"]}, who("lxa"), f"Employer validation recorded: {len(EMPLOYERS)} panels validated all {n} tasks.", "define"
        )


def _team(pid: int) -> None:
    from .studio import save_team, team

    with session() as s:
        cur = team(s, pid)
        if any(m.get("name") for m in cur["members"]):
            return
        bp = get_record(s, pid, "blueprint")
        courses = [c["course_id"] for c in bp.data["courses"]] if bp else []
    rows = [
        ("sme1", "Magic SME (vendor-provided)", "Security operations, SIEM, incident response", "CySA+, Security+; 9 years SOC", courses[:3]),
        ("sme2", "Magic SME (vendor-provided)", "Identity, cryptography, governance and risk", "CISSP; 12 years", courses[2:]),
        ("sme3", "Magic SME (vendor-provided)", "Second-SME accuracy review", "GCIH, Security+; 8 years", courses),
        ("lxa", "Magic Learning Experience Architect", "Skills map, Blueprint", "M.Ed. instructional design", courses),
        ("id", "Magic Instructional Designer", "Module design", "Quality Matters peer reviewer", courses),
        ("a11y", "Magic Accessibility Specialist", "WCAG 2.1 AA", "CPACC", courses),
        ("editor", "Magic Editor", "Style, voice, provenance", "", courses),
        ("qa", "Magic Content Quality Owner", "Weekly quality sampling and acceptance", "M.S. instructional technology", courses),
        ("pm", "Magic Project Manager", "Schedule, gates, reporting", "PMP", courses),
        ("client", "Client Program Lead", "Approves Blueprint and content", "", courses),
    ]
    members = [
        {"name": who(k), "role": role, "org": "Client" if role.startswith("Client") else "Magic", "expertise": ex, "credentials": cr, "courses": cs, "location": "US"}
        for k, role, ex, cr, cs in rows
    ]
    save_team(pid, members, who("pm"))


def _qa_sample(pid: int) -> int:
    """Score this week's QA sample on the six criteria."""
    from . import quality

    with session() as s:
        queue, _week = quality.sample_queue(s, pid)
    n = 0
    for i, row in enumerate(queue):
        if row.get("score"):
            continue
        sc = {c: 4 for c, _ in quality.CRITERIA}
        if i % 3 == 1:
            sc["instruction"] = 3
        if i % 4 == 2:
            sc["accessibility"] = 3
        err = quality.save_sample(pid, row["key"], sc, "Meets standard; minor wording noted for the editor." if 3 in sc.values() else "", who("qa"))
        n += not err
    return n


def _deliverables(pid: int) -> int:
    """Submit and accept the register deliverables that are due by release (recurring monthly reports wait for month end)."""
    from . import spec as S

    with session() as s:
        due = [d for d in S.deliverables(s, pid) if not d["how"].startswith("gate:") and d["phase"] != "Operate" and not d["accepted"]]
    for d in due:
        S.submit_deliverable(pid, d["code"], who("pm"), "Generated from the Program record and checked before submission.")
        S.decide_deliverable(pid, d["code"], "accept", who("client"), "Accepted against the template criteria.")
    return len(due)


def redate_deliverables(pid: int) -> int:
    """The sample runs ahead of its kickoff, so the register records each submission on the planned engagement
    calendar: two business days before the milestone date, accepted three business days later, inside the review window."""
    import datetime as dt

    from . import spec as S

    def back_days(d, n):
        while n > 0:
            d -= dt.timedelta(days=1)
            if d.weekday() < 5:
                n -= 1
        return d

    n = 0
    with locked(pid) as s:
        window = int(S.get_spec(s, pid)["task_order"].get("review_window_days", 5))
        due = {d["code"]: d["due"] for d in S.deliverables(s, pid)}
        for r in list_records(s, pid, "deliverable"):
            planned = due.get(r.key)
            if not planned or not r.data.get("rounds") or not planned[:4].isdigit():
                continue
            d = dict(r.data)
            rounds = []
            for rd in d["rounds"]:
                rd = dict(rd)
                sub = back_days(dt.date.fromisoformat(planned), 2)
                rd["submitted_at"] = sub.isoformat()
                rd["due"] = S.add_business_days(sub, window).isoformat()
                if rd.get("decision"):
                    rd["decided_at"] = S.add_business_days(sub, 3).isoformat()
                rounds.append(rd)
            d["rounds"] = rounds
            r.data = d
            n += 1
    return n


def requa(pid: int) -> None:
    from .stages.qa import run_program_qa

    run_program_qa(pid, {})


def _existing() -> int | None:
    with session() as s:
        for p in s.execute(select(Program).order_by(Program.id)).scalars():
            if (p.brief or {}).get("showcase_key") == SHOWCASE_KEY and not (p.brief or {}).get("archived"):
                return p.id
    return None


def _claim_mine(queues: list, pids: set):
    """Claim the next queued job of the showcase Program; other Programs' jobs are left to the workers."""
    from sqlalchemy import or_

    from .db import now

    with session() as s:
        q = (
            select(Job)
            .where(Job.status == "queued", Job.queue.in_(queues), Job.program_id.in_(pids), or_(Job.available_at.is_(None), Job.available_at <= now()))
            .order_by(Job.id)
            .limit(1)
        )
        if not config.IS_SQLITE:
            q = q.with_for_update(skip_locked=True)
        job = s.execute(q).scalar_one_or_none()
        if job is None:
            return None
        job.status, job.worker, job.started_at = "running", f"worker-{job.queue}", now()
        job.attempts += 1
        s.flush()
        s.expunge(job)
        return job


def _drain(pids: set, budget_s: float) -> int:
    """Run queued jobs of the showcase in this process, the way a worker would; the hosted workers may take some too."""
    from .worker import TASKS

    n, t0 = 0, time.time()
    while time.time() - t0 < budget_s:
        with session() as s:
            mine = s.execute(select(Job.id).where(Job.status == "queued", Job.program_id.in_(pids)).limit(1)).first()
            if mine is None:
                return n
        job = _claim_mine(config.ALL_QUEUES, pids)
        if job is None:  # queued but not yet available (backoff), or taken by a hosted worker
            time.sleep(2.0)
            continue
        tok = demo.set_current(job.program_id)
        try:
            p = dict(job.payload or {})
            p["_worker"] = f"worker:{job.queue}"
            TASKS[job.task](job.program_id, p)
            finish(job.id, True)
        except Exception as e:
            finish(job.id, False, repr(e))
            print(f"  job {job.task} failed: {e!r}", flush=True)
        finally:
            demo.reset(tok)
        advance(job.program_id)
        n += 1
    return n


def _release(pid: int) -> str:
    with session() as s:
        return s.get(Program, pid).release_version or ""


def _run_to_release(pid: int, want_change: str = "", rounds: int = 600) -> str:
    for i in range(rounds):
        ran = _drain({pid}, 300)
        rel = _release(pid)
        if rel and rel != want_change:
            return rel
        if i == 2:
            _team(pid)
        if not decide_pending(pid) and not ran:
            time.sleep(10)  # hosted workers are drafting; check again shortly
        if i % 10 == 9:
            with session() as s:
                p = s.get(Program, pid)
                print(f"  stage {p.stage}, status {p.status}", flush=True)
    return _release(pid)


def _cohort_ready(pid: int) -> bool:
    rel = _release(pid)
    with session() as s:
        return bool(rel and get_record(s, pid, "cohort", rel))


def _wait_cohort(pid: int) -> None:
    for _ in range(30):
        if _cohort_ready(pid):
            return
        _drain({pid}, 120)
        advance(pid)


def _tickets(pid: int, status: str = "proposed") -> list[dict]:
    with session() as s:
        return [r.data for r in list_records(s, pid, "ticket") if r.data.get("status") == status]


def _maintenance(pid: int) -> None:
    """Approve the fixes the first cohort pointed to and ship them as the maintenance release."""
    for t in _tickets(pid):
        if t.get("change_class") == "material":
            decide_ticket(pid, t["ticket_id"], "approve", who("client"), "Client", "material", "Approved for release 1.1.")
        else:
            decide_ticket(pid, t["ticket_id"], "approve", who("lxa"), "Magic", "routine", "Approved for release 1.1.")
    before = _release(pid)
    rel = _run_to_release(pid, want_change=before, rounds=300)
    print(f"  maintenance release {rel or 'pending'} (was {before})", flush=True)


def _close_tickets(pid: int) -> None:
    """Decide what the 1.1 cohort raised: monitored into the next quarterly review rather than another release."""
    for t in _tickets(pid):
        cls = t.get("change_class") or "routine"
        by, role = (who("client"), "Client") if cls == "material" else (who("lxa"), "Magic")
        decide_ticket(pid, t["ticket_id"], "reject", by, role, cls, _defer_note(t))


def _defer_note(t: dict) -> str:
    if t["signal"].startswith("Item") and "Almost everyone" in t.get("detail", ""):
        return "Deferred to the quarterly item review: formative knowledge-check item, where high facility is expected."
    if t["signal"].startswith("Item"):
        return "Deferred to the quarterly item review with the subject matter expert."
    return "Deferred to the quarterly review; the signal is within tolerance in release 1.1."


def renote_deferred(pid: int) -> int:
    """Re-word the deferral notes on decided tickets with the reason that applies to each signal."""
    n = 0
    with locked(pid) as s:
        for r in list_records(s, pid, "ticket"):
            d = dict(r.data)
            dec = dict(d.get("decision") or {})
            if d.get("status") != "rejected" or not dec.get("note", "").startswith("Deferred"):
                continue
            new = _defer_note(d)
            old = dec["note"]
            dec["note"] = new
            d["decision"] = dec
            d["ai_proposed_response"] = d.get("ai_proposed_response", "").replace("Reviewer note: " + old, "Reviewer note: " + new)
            r.data = d
            n += 1
    return n


def _refresh(pid: int) -> None:
    with session() as s:
        sm = get_record(s, pid, "skills_map")
        if sm and sm.data.get("last_refresh"):
            return
        import datetime as dt

        q = f"{dt.date.today().year}Q{(dt.date.today().month - 1) // 3 + 1}"
        enqueue(s, pid, "refresh", "refresh.lightcast", f"refresh.lightcast:{q}", {"quarter": q})
    _drain({pid}, 600)
    # a refresh can raise tickets for demand shifts; decide them so nothing waits
    _close_tickets(pid)
    _drain({pid}, 120)


def _governance(pid: int) -> None:
    from . import governance

    if any((i.get("title") or "").startswith("Tutor answered outside the released Module") for i in governance.incidents()):
        return
    governance.report_incident(
        "Tutor answered outside the released Module",
        "A learner asked about a lab tool not covered in Course 2. The tutor declined but suggested an external link.",
        "moderate",
        NAME,
        "tutor",
        who("qa"),
    )
    first = next(i for i in governance.incidents() if i.get("title", "").startswith("Tutor answered outside"))
    governance.resolve_incident(first["id"], "Guardrail tightened: links only to released Modules. Added a test case to the tutor evaluation set.", who("qa"))
    governance.log_change("Tutor guardrail updated: answers link only to released Modules.", who("lxa"))


def _say_cohort(pid: int) -> None:
    with session() as s:
        for rel in ("1.0", "1.1"):
            m = get_record(s, pid, "metrics", rel)
            if m:
                c = m.data.get("completion", {})
                print(f"  release {rel}: {c.get('within_150_pct')} percent completed within 150 percent (target {c.get('target_150_pct')})", flush=True)


def load(mock: bool = False) -> int:
    init_db()
    pid = _existing()
    if pid:
        print(f"{NAME}: present as Program {pid}; resuming", flush=True)
    else:
        b = dict(sample_brief(), name=NAME, showcase_key=SHOWCASE_KEY)
        if mock:
            b["demo"] = True
        pid = create_program(b)
        with session() as s:
            mode = "built-in templates (mock)" if mock else f"Lightcast {'live' if config.LIGHTCAST_LIVE else 'mock'}, Claude {'live' if config.LLM_LIVE else 'mock'}"
            log(s, pid, who("pm"), "setup", f"Sample Program: {mode}; reviewers shown by role (sample); simulated learner cohorts.")
        print(f"{NAME}: created as Program {pid}", flush=True)
    t0 = time.time()
    rel = _run_to_release(pid)
    print(f"  released {rel or 'NOT YET'} in {int(time.time() - t0)} s", flush=True)
    _wait_cohort(pid)
    if rel == "1.0":
        _qa_sample(pid)
        _maintenance(pid)
        _wait_cohort(pid)
    _drain({pid}, 300)
    _close_tickets(pid)
    _qa_sample(pid)
    _refresh(pid)
    _deliverables(pid)
    _governance(pid)
    _drain({pid}, 120)
    _say_cohort(pid)
    return pid


def set_archived(ids: list[int], value: bool) -> None:
    init_db()
    with session() as s:
        for i in ids:
            p = s.get(Program, i)
            if not p:
                print(f"Program {i}: not found")
                continue
            b = dict(p.brief or {})
            if value:
                b["archived"] = True
            else:
                b.pop("archived", None)
            p.brief = b
            log(s, i, "Administrator", "setup", "Program archived (hidden from lists)." if value else "Program restored to lists.")
            print(f"Program {i}: {'archived' if value else 'restored'}  {p.name}")


def status() -> None:
    init_db()
    with session() as s:
        for p in s.execute(select(Program).order_by(Program.id)).scalars():
            b = p.brief or {}
            tag = "archived" if b.get("archived") else ("showcase" if b.get("showcase_key") else ("demo" if b.get("demo") else ""))
            print(f"{p.id:>4}  {p.name[:58]:<58}  stage {p.stage:<10} release {p.release_version or '-':<6} {p.status:<9} {tag}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--archive", nargs="+", type=int)
    ap.add_argument("--unarchive", nargs="+", type=int)
    ap.add_argument("--redate", type=int, help="put a Program's register submissions on its planned calendar")
    ap.add_argument("--requa", type=int, help="rebuild a Program's QA report")
    ap.add_argument("--renote", type=int, help="re-word deferral notes on a Program's decided tickets")
    a = ap.parse_args(argv)
    if a.renote:
        init_db()
        print("renoted", renote_deferred(a.renote))
        return
    if a.redate or a.requa:
        init_db()
        if a.redate:
            print("redated", redate_deliverables(a.redate))
        if a.requa:
            requa(a.requa)
            print("qa report rebuilt")
        return
    if a.archive or a.unarchive:
        set_archived(a.archive or a.unarchive, bool(a.archive))
        return
    if a.status:
        status()
        return
    t0 = time.time()
    pid = load(mock=a.mock)
    print(json.dumps({"program": pid, "seconds": int(time.time() - t0)}), flush=True)
    status()


if __name__ == "__main__":
    main(sys.argv[1:])
