"""Test setup: a throwaway SQLite database, mock Lightcast and Claude, and helpers to sign in and drain the job queue.

Environment is set before the engine package is imported, because engine.config reads it at import time.
"""

from __future__ import annotations

import os
import tempfile

_DB = os.path.join(tempfile.mkdtemp(prefix="studio-test-"), "test.db")
os.environ.update(
    {
        "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite:///{_DB}",
        "APP_PASSWORD": "bootstrap-pass-123",
        "ENVIRONMENT": "test",
        "FORCE_MOCK_LLM": "1",
        "FORCE_MOCK_LIGHTCAST": "1",
        "EMBEDDED_WORKERS": "false",
        "LOG_FORMAT": "text",
        "LOG_LEVEL": "WARNING",
        "DEMO_FEATURES": "true",
    }
)
os.environ.pop("ANTHROPIC_API_KEY", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from engine import auth, rbac  # noqa: E402
from engine.db import Job, init_db, session  # noqa: E402

BASE = "http://testserver"
PASSWORD = "realpass12345"
ROLE_USERS = {
    "pm1": rbac.PM,
    "lxa1": rbac.LXA,
    "sme1": rbac.SME,
    "id1": rbac.ID,
    "a11y1": rbac.A11Y,
    "ed1": rbac.ED,
    "cqo1": rbac.CQO,
    "gov1": rbac.GOV,
    "sponsor1": rbac.U_SPONSOR,
    "lead1": rbac.U_LEAD,
    "rev1": rbac.U_REVIEW,
}


@pytest.fixture(scope="session")
def app():
    init_db()
    from engine.web.app import app as _app

    return _app


def make_client(app) -> TestClient:
    c = TestClient(app, base_url=BASE)
    c.headers.update({"Origin": BASE})  # same-site requests, like a browser
    return c


@pytest.fixture(scope="session")
def admin(app):
    c = make_client(app)
    r = c.post("/login", data={"username": "admin", "password": "bootstrap-pass-123"}, follow_redirects=False)
    assert r.status_code == 303 and "sce_session" in r.cookies
    return c


@pytest.fixture(scope="session")
def users(app, admin):
    for u, role in ROLE_USERS.items():
        uid, err = auth.create_user(u, u.upper(), "", role, PASSWORD, must_change=False)
        assert uid or "taken" in err
    return ROLE_USERS


@pytest.fixture(scope="session")
def as_user(app, users):
    cache = {}

    def get(name: str) -> TestClient:
        if name not in cache:
            c = make_client(app)
            r = c.post("/login", data={"username": name, "password": PASSWORD}, follow_redirects=False)
            assert r.status_code == 303, f"login failed for {name}"
            cache[name] = c
        return cache[name]

    return get


def drain(max_jobs: int = 2000) -> int:
    """Run queued jobs synchronously, the way a worker would, until the queue is empty."""
    from engine import config
    from engine.orchestrator import advance
    from engine.queue import claim, finish
    from engine.worker import TASKS

    n = 0
    while n < max_jobs:
        with session() as s:
            for j in s.query(Job).filter(Job.status == "queued", Job.available_at.isnot(None)):
                j.available_at = None  # tests do not wait out retry backoff
        job = claim(config.ALL_QUEUES, "test-worker")
        if job is None:
            return n
        try:
            TASKS[job.task](job.program_id, dict(job.payload or {}))
            finish(job.id, True)
        except Exception as e:  # surface failures in the test that caused them
            finish(job.id, False, repr(e))
            raise
        advance(job.program_id)
        n += 1
    raise AssertionError("queue did not drain")
