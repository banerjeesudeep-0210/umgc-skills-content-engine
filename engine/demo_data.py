"""Load showcase data: demo Programs on all three methodology profiles, run end to end on the built-in templates and
the mock taxonomy (no Claude or Lightcast calls), each released to a simulated cohort of learners, with a maintenance
release, improvement tickets, a crosswalk pair and AI governance records. Every insight in the studio then has data.

Usage (Render shell or locally):  python -m engine.demo_data            load, skipping demo Programs already present
                                  python -m engine.demo_data --status   list demo Programs and where each stands
Safe to run twice: a demo Program that exists is resumed, not duplicated. Real Programs are never touched."""

from __future__ import annotations

import argparse
import json
import sys
import time

from sqlalchemy import select

from . import config, demo
from .db import Job, Program, get_record, init_db, list_records, log, session
from .orchestrator import advance, decide_ticket
from .programs import autopilot_step, brief_from_fields, create_program, sample_brief
from .queue import finish

WHO = "Demo reviewer (showcase data)"

SHOWCASE = [
    {"key": "noncredit", "name": "Cybersecurity Operations Foundations (Security+ aligned) | Demo"},
    {"key": "credit", "name": "CMIT 320 Network Security | Demo"},
    {"key": "cbe", "name": "CMIT 320 Network Security, competency-based | Demo"},
]


def _brief(key: str, name: str) -> dict:
    if key == "noncredit":
        b = sample_brief()
    else:
        f = json.loads((config.SEED / "cmit320_credit.json").read_text("utf-8"))
        if key == "cbe":
            f["competency_based"] = "on"
        b, _prof, err = brief_from_fields(f)
        if err:
            raise SystemExit(f"demo brief for {key}: {err}")
    b = dict(b, name=name, demo=True, demo_key=key)
    return b


def _existing() -> dict:
    with session() as s:
        return {(p.brief or {}).get("demo_key"): p.id for p in s.execute(select(Program)).scalars() if (p.brief or {}).get("demo")}


def _claim_mine(queues: list, pids: set):
    """Claim the next queued job, but only one belonging to a demo Program; real Programs' jobs are left to the workers."""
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
        job.status, job.worker, job.started_at = "running", "demo-loader", now()
        job.attempts += 1
        s.flush()
        s.expunge(job)
        return job


def _drain(pids: set, budget_s: float) -> int:
    """Run queued jobs of the demo Programs in this process, the way a worker would. Render workers may take some too;
    they treat demo Programs the same way, so either path gives the same result."""
    from .worker import TASKS

    n, t0 = 0, time.time()
    queues = config.ALL_QUEUES
    while time.time() - t0 < budget_s:
        with session() as s:
            mine = s.execute(select(Job.id).where(Job.status == "queued", Job.program_id.in_(pids)).limit(1)).first()
            if mine is None:
                return n
            for j in s.query(Job).filter(Job.status == "queued", Job.program_id.in_(pids), Job.available_at.isnot(None)):
                j.available_at = None
        job = _claim_mine(queues, pids)
        if job is None:
            time.sleep(0.5)
            continue
        tok = demo.set_current(job.program_id)
        try:
            p = dict(job.payload or {})
            p["_worker"] = "worker:demo"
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


def _run_to_release(pid: int, label: str, want_change: str = "", rounds: int = 90) -> str:
    """Drain and autopilot until the Program has a release (or a release other than want_change)."""
    for i in range(rounds):
        _drain({pid}, 240)
        rel = _release(pid)
        if rel and rel != want_change:
            return rel
        autopilot_step(pid, WHO)
        if i % 10 == 9:
            with session() as s:
                p = s.get(Program, pid)
                print(f"  {label}: stage {p.stage}, status {p.status}", flush=True)
    return _release(pid)


def _cohort_ready(pid: int) -> bool:
    rel = _release(pid)
    with session() as s:
        return bool(rel and get_record(s, pid, "cohort", rel))


def _maintenance(pid: int, label: str) -> None:
    """Approve the routine tickets the first cohort raised, so the Program cuts a maintenance release."""
    with session() as s:
        tickets = [r.data for r in list_records(s, pid, "ticket")]
    routine = [t for t in tickets if t.get("status") == "proposed" and t.get("change_class") == "routine"][:2]
    for t in routine:
        decide_ticket(pid, t["ticket_id"], "approve", WHO, "Magic", "routine", "Approved for the next maintenance release.")
    # material tickets stay waiting on purpose: Improvement and My work then show a client decision pending
    if routine:
        before = _release(pid)
        rel = _run_to_release(pid, label, want_change=before, rounds=40)
        print(f"  {label}: maintenance release {rel or 'pending'} (was {before})", flush=True)


def _governance() -> None:
    from . import governance

    rows = governance.incidents()
    if any("[demo]" in (i.get("title") or "") for i in rows):
        return
    governance.report_incident(
        "[demo] Tutor answered outside the released Module",
        "A learner asked about a lab tool not covered in Course 2. The tutor declined but suggested an external link.",
        "moderate",
        SHOWCASE[0]["name"],
        "tutor",
        WHO,
    )
    first = next(i for i in governance.incidents() if i.get("title", "").startswith("[demo] Tutor"))
    governance.resolve_incident(
        first["id"],
        "Guardrail tightened: links only to released Modules. Added a test case to the tutor evaluation set.",
        WHO,
    )
    governance.report_incident(
        "[demo] Draft cited a source outside the approved pack",
        "Build check flagged one citation in M-3.2 r1. Gate 1 returned it; r2 cites SRC-EXAM only.",
        "low",
        SHOWCASE[1]["name"],
        "M-3.2",
        WHO,
    )
    governance.log_change("[demo] Tutor guardrail updated: answers link only to released Modules.", WHO)


def load() -> dict:
    init_db()
    have = _existing()
    out = {}
    for spec_ in SHOWCASE:
        k = spec_["key"]
        if k in have:
            pid = have[k]
            print(f"{spec_['name']}: already present as Program {pid}; resuming", flush=True)
        else:
            pid = create_program(_brief(k, spec_["name"]))
            with session() as s:
                log(s, pid, WHO, "setup", "Showcase Program: runs on the built-in templates and the mock taxonomy, with a simulated cohort.")
            print(f"{spec_['name']}: created as Program {pid}", flush=True)
        out[k] = pid
        t0 = time.time()
        rel = _run_to_release(pid, spec_["name"])
        print(f"  released {rel or 'NOT YET'} in {int(time.time() - t0)} s", flush=True)
        for _ in range(20):
            if _cohort_ready(pid):
                break
            _drain({pid}, 120)
            advance(pid)
        print(f"  simulated cohort: {'ready' if _cohort_ready(pid) else 'pending'}", flush=True)
        if rel == "1.0":
            _maintenance(pid, spec_["name"])
        _drain({pid}, 120)
    if "noncredit" in out and "credit" in out:
        from .method import crosswalk as cw

        with session() as s:
            if not cw.paired_ids(s, out["noncredit"]):
                try:
                    cw.set_pair(s, out["noncredit"], out["credit"], WHO)
                    print("Crosswalk: paired the noncredit and credit demo Programs", flush=True)
                except Exception as e:  # pairing is a nice-to-have for the demo
                    print(f"Crosswalk pairing skipped: {e!r}", flush=True)
        _drain(set(out.values()), 120)
    _governance()
    return out


def status() -> None:
    init_db()
    with session() as s:
        for p in s.execute(select(Program).order_by(Program.id)).scalars():
            if (p.brief or {}).get("demo"):
                print(f"{p.id:>4}  {p.name[:60]:<60}  stage {p.stage:<10} release {p.release_version or '-':<6} {p.status}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args(argv)
    if a.status:
        status()
        return
    t0 = time.time()
    out = load()
    print(json.dumps({"programs": out, "seconds": int(time.time() - t0)}), flush=True)
    status()


if __name__ == "__main__":
    main(sys.argv[1:])
