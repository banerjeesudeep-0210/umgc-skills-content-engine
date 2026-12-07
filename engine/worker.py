"""Background worker. One process serves one pool of queues.

python -m engine.worker --pool build          # one Render background worker per pool
python -m engine.worker --pool all            # every queue in one process (laptop)
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import socket
import threading
import time
import traceback

from sqlalchemy import select

from . import config, demo, logging_setup, outline, sources
from .db import WorkerBeat, init_db, log, now, session
from .orchestrator import advance
from .queue import claim, finish, reset_stuck
from .stages import build, define, deliver, design, improve, learn, measure, qa

_log = logging.getLogger(__name__)

TASKS = {
    "skills.define": define.run,
    "refresh.lightcast": improve.run_refresh,
    "design.blueprint": design.run,
    "design.outline": outline.run,
    "build.asset": build.run,
    "qa.asset_checks": qa.run_asset_checks,
    "qa.program": qa.run_program_qa,
    "deliver.release": deliver.run,
    "learn.cohort": learn.run_cohort,
    "measure.compute": measure.run,
    "improve.scan": improve.run_scan,
    "ingest.source": sources.run_ingest,
}


def _beat(name, pool, queues, inc=0):
    try:
        with session() as s:
            w = s.execute(select(WorkerBeat).where(WorkerBeat.name == name)).scalar_one_or_none()
            if not w:
                w = WorkerBeat(name=name, pool=pool, queues=",".join(queues), jobs_done=0)
                s.add(w)
            w.last_seen = now()
            w.jobs_done = (w.jobs_done or 0) + inc
    except Exception:
        _log.warning("worker: non-fatal error", exc_info=True)


def work_loop(pool: str, queues: list[str], name: str, stop: threading.Event | None = None):
    _beat(name, pool, queues)
    last_beat = time.time()
    while not (stop and stop.is_set()):
        job = claim(queues, name)
        if job is None:
            if time.time() - last_beat > 20:
                _beat(name, pool, queues)
                last_beat = time.time()
            time.sleep(config.WORKER_POLL_SECONDS)
            continue
        fn = TASKS.get(job.task)
        try:
            if fn is None:
                raise RuntimeError(f"Unknown task {job.task}")
            payload = dict(job.payload or {})
            payload["_worker"] = f"worker:{pool}"
            tok = demo.set_current(job.program_id)
            try:
                fn(job.program_id, payload)
            finally:
                demo.reset(tok)
            finish(job.id, True)
            _beat(name, pool, queues, 1)
        except Exception as e:
            err = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            _log.error("job failed: %s", f"{type(e).__name__}: {e}", extra={"program_id": job.program_id, "job_id": job.id, "task": job.task, "pool": pool})
            finish(job.id, False, err)
            try:
                with session() as s:
                    log(s, job.program_id, name, "error", f"{job.task} failed (attempt {job.attempts}): {type(e).__name__}: {e}")
            except Exception:
                _log.warning("worker: non-fatal error", exc_info=True)
        try:
            advance(job.program_id)
        except Exception:
            _log.exception("advance failed after job", extra={"program_id": job.program_id, "job_id": job.id})


def start_embedded(threads_per_pool: dict | None = None) -> list[threading.Thread]:
    """Run every pool as threads in this process (EMBEDDED_WORKERS=true or local dev)."""
    threads_per_pool = threads_per_pool or {"build": 3, "qa": 2}
    out = []
    host = socket.gethostname()[:20]
    for pool, queues in config.POOLS.items():
        for i in range(threads_per_pool.get(pool, 1)):
            t = threading.Thread(target=work_loop, args=(pool, queues, f"{pool}-{host}-t{i + 1}"), daemon=True)
            t.start()
            out.append(t)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default=os.getenv("WORKER_POOL", "all"))
    ap.add_argument("--threads", type=int, default=int(os.getenv("WORKER_THREADS", "1")))
    a = ap.parse_args()
    logging_setup.setup()
    init_db()
    reset_stuck()
    queues = config.ALL_QUEUES if a.pool == "all" else config.POOLS[a.pool]
    host = os.getenv("RENDER_INSTANCE_ID", socket.gethostname())[-12:] + f"-{os.getpid()}"
    _log.info(
        "worker pool %s serving %s with %s thread(s); Lightcast %s, Claude %s",
        a.pool,
        queues,
        a.threads,
        "live" if config.LIGHTCAST_LIVE else "mock",
        "live" if config.LLM_LIVE else "mock",
        extra={"pool": a.pool},
    )
    stop = threading.Event()

    def _graceful(signum, _frame):  # Render sends SIGTERM on deploy: finish the current job, then exit
        _log.info("signal %s: finishing current jobs before exit", signum, extra={"pool": a.pool})
        stop.set()

    signal.signal(signal.SIGTERM, _graceful)
    signal.signal(signal.SIGINT, _graceful)
    ths = [threading.Thread(target=work_loop, args=(a.pool, queues, f"{a.pool}-{host}-t{i + 1}", stop), daemon=True) for i in range(a.threads)]
    for t in ths:
        t.start()
    while any(t.is_alive() for t in ths):
        for t in ths:
            t.join(timeout=1)
    _log.info("worker pool %s stopped", a.pool, extra={"pool": a.pool})


if __name__ == "__main__":
    main()
