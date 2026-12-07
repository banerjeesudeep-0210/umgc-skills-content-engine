"""Demo Programs: Programs marked demo in their brief never call Claude or Lightcast, whatever keys are set.

Workers and the web app run demo Programs on the built-in drafting templates and the mock taxonomy, so showcase data
costs nothing and repeats exactly. The current Program is carried in a context variable set around every job."""

from __future__ import annotations

import contextvars

_current: contextvars.ContextVar = contextvars.ContextVar("studio_program", default=None)
_cache: dict = {}


def set_current(program_id):
    return _current.set(program_id)


def reset(token) -> None:
    _current.reset(token)


def is_demo(program_id=None) -> bool:
    pid = program_id or _current.get()
    if not pid:
        return False
    if pid not in _cache:
        from .db import Program, session

        with session() as s:
            p = s.get(Program, int(pid))
            _cache[pid] = bool(p and (p.brief or {}).get("demo"))
    return _cache[pid]
