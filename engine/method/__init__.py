"""Methodology depth on the shared spine: task lists, sequences, time maps, alignment, mastery, release checks and
the Crosswalk. Every view, check and release criterion is registered by key; the Program's methodology profile says
which ones apply. Page code asks the registry; it never branches on program type.

Editable work is stored as records of kind "method" (key = the artifact). Anything not yet saved is drafted from
the skills map and Blueprint on read, so older Programs show the same screens without a backfill.
"""

from __future__ import annotations

from ..db import get_record, log, now, put_record

VIEWS: dict[tuple[str, str], callable] = {}
CHECKS: dict[str, callable] = {}
CRITERIA: dict[str, callable] = {}


def view(section: str, tab: str):
    def deco(fn):
        VIEWS[(section, tab)] = fn
        return fn

    return deco


def check(cid: str):
    def deco(fn):
        CHECKS[cid] = fn
        return fn

    return deco


def criterion(cid: str):
    def deco(fn):
        CRITERIA[cid] = fn
        return fn

    return deco


def saved(s, pid: int, key: str) -> dict | None:
    r = get_record(s, pid, "method", key)
    return r.data if r else None


def save(s, pid: int, key: str, data: dict, by: str, what: str, stage: str = "design") -> None:
    d = dict(data)
    d["saved_by"], d["saved_at"] = by, now().isoformat(timespec="seconds")
    put_record(s, pid, "method", key, d, status="saved", bump=True)
    log(s, pid, by, stage, what)


def stamp(by: str, role: str = "") -> dict:
    return {"by": by, "role": role, "at": now().isoformat(timespec="seconds")}


def load_all() -> None:
    """Import the modules that register views, checks and criteria."""
    from . import cbe, credit, crosswalk, gate, noncredit, pell, shared  # noqa: F401


def context(s, pid: int, section: str, tab: str, profile: dict, request) -> dict | None:
    load_all()
    fn = VIEWS.get((section, tab))
    if fn is None:
        return None
    return fn(s, pid, profile, request)
