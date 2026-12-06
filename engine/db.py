"""Database: one schema that runs on SQLite (laptop) and Postgres (Render).

Tables
  programs     one row per Program (Statement of Work)
  records      every artifact the workflow produces, keyed by (program, kind, key): skills map, blueprint,
               assets (Modules and assessments), QA report, releases, tickets, metrics ...
  jobs         the work queue the workers pull from
  gates        human decisions: Client approval gates and the five Magic validation gates per asset
  events       audit trail shown on every Program page
  api_calls    every Lightcast and Claude call (the API_Calls sheet in the workbook)
  statements   xAPI statements from the learner layer
  workers      worker heartbeats, so the dashboard shows which pools are alive
"""

from __future__ import annotations

import datetime as dt
import logging
import threading as _th
from contextlib import contextmanager

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, create_engine, event, select
from sqlalchemy import text as _text
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

_log = logging.getLogger(__name__)

Base = declarative_base()


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


class Program(Base):
    __tablename__ = "programs"
    id = Column(Integer, primary_key=True)
    name = Column(String(300), nullable=False)
    brief = Column(JSON, nullable=False)
    stage = Column(String(40), default="define")
    status = Column(String(40), default="running")
    release_version = Column(String(20), default="")
    methodology_profile_id = Column(Integer, nullable=True, index=True)
    methodology_profile_version = Column(String(20), nullable=True)
    created_at = Column(DateTime, default=now)
    updated_at = Column(DateTime, default=now, onupdate=now)


class MethodologyProfile(Base):
    """One stored version of an instructional design methodology profile (see engine/methodology.py)."""

    __tablename__ = "methodology_profiles"
    __table_args__ = (UniqueConstraint("key", "version"),)
    id = Column(Integer, primary_key=True)
    key = Column(String(60), nullable=False, index=True)
    version = Column(String(20), nullable=False)
    name = Column(String(200), nullable=False)
    program_type = Column(String(40), nullable=False)
    definition = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=now)


class Record(Base):
    __tablename__ = "records"
    __table_args__ = (UniqueConstraint("program_id", "kind", "key"),)
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, ForeignKey("programs.id"), index=True)
    kind = Column(String(40), index=True)
    key = Column(String(120))
    status = Column(String(40), default="")
    version = Column(Integer, default=1)
    data = Column(JSON, default=dict)
    updated_at = Column(DateTime, default=now, onupdate=now)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("program_id", "dedupe_key"),)
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, ForeignKey("programs.id"), index=True)
    queue = Column(String(30), index=True)
    task = Column(String(60))
    dedupe_key = Column(String(200))
    payload = Column(JSON, default=dict)
    status = Column(String(20), default="queued", index=True)  # queued, running, done, failed
    attempts = Column(Integer, default=0)
    worker = Column(String(80), default="")
    error = Column(Text, default="")
    created_at = Column(DateTime, default=now)
    available_at = Column(DateTime, index=True)  # retry backoff: not claimed before this time
    started_at = Column(DateTime)
    finished_at = Column(DateTime)


class Gate(Base):
    __tablename__ = "gates"
    __table_args__ = (UniqueConstraint("program_id", "gate_key"),)
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, ForeignKey("programs.id"), index=True)
    gate_key = Column(String(160))
    kind = Column(String(20))  # client or validation
    label = Column(String(200))
    owner_role = Column(String(120))
    status = Column(String(20), default="pending")  # pending, approved, returned
    decided_by = Column(String(120), default="")
    note = Column(Text, default="")
    evidence = Column(JSON, default=dict)
    opened_at = Column(DateTime, default=now)
    decided_at = Column(DateTime)


class Event(Base):
    __tablename__ = "events"
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, index=True)
    at = Column(DateTime, default=now, index=True)
    actor = Column(String(80))
    stage = Column(String(40))
    message = Column(Text)


class ApiCall(Base):
    __tablename__ = "api_calls"
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, index=True)
    at = Column(DateTime, default=now)
    service = Column(String(30))
    mode = Column(String(10))
    method = Column(String(10))
    path = Column(String(300))
    purpose = Column(String(200))
    status = Column(String(20))
    ms = Column(Integer, default=0)


class Statement(Base):
    __tablename__ = "statements"
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, index=True)
    learner = Column(String(40), index=True)
    verb = Column(String(30), index=True)
    object_id = Column(String(80), index=True)
    result_score = Column(Float)
    result_success = Column(Boolean)
    duration_min = Column(Float)
    extra = Column(JSON, default=dict)
    at = Column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(80), unique=True, index=True)
    name = Column(String(160))
    email = Column(String(200), default="")
    role = Column(String(80))
    password_hash = Column(String(300))
    active = Column(Boolean, default=True)
    expertise = Column(Text, default="")
    must_change = Column(Boolean, default=False)
    session_version = Column(Integer, nullable=False, default=0, server_default="0")  # bump to sign the user out everywhere
    created_at = Column(DateTime, default=now)
    last_login = Column(DateTime)


class ProgramMember(Base):
    """Which client accounts can see which Programs. Magic roles see every Program."""

    __tablename__ = "program_members"
    __table_args__ = (UniqueConstraint("program_id", "user_id"),)
    id = Column(Integer, primary_key=True)
    program_id = Column(Integer, ForeignKey("programs.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    added_at = Column(DateTime, default=now)


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String(80), primary_key=True)
    value = Column(Text)


class LlmCache(Base):
    """One stored answer per unique model input, so the same input returns the same output (repeatability)."""

    __tablename__ = "llm_cache"
    key = Column(String(64), primary_key=True)
    prompt_id = Column(String(60), index=True)
    model = Column(String(80))
    text = Column(Text)
    created_at = Column(DateTime, default=now)


class CollabRoom(Base):
    __tablename__ = "collab_rooms"
    room = Column(String(200), primary_key=True)
    state = Column(LargeBinary)
    seeded_by = Column(String(120), default="")
    updated_at = Column(DateTime, default=now, onupdate=now)


class WorkerBeat(Base):
    __tablename__ = "workers"
    id = Column(Integer, primary_key=True)
    name = Column(String(80), unique=True)
    pool = Column(String(30))
    queues = Column(String(200))
    last_seen = Column(DateTime, default=now)
    jobs_done = Column(Integer, default=0)


_kwargs = {"future": True, "pool_pre_ping": True}
if config.IS_SQLITE:
    _kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
engine = create_engine(config.DATABASE_URL, **_kwargs)

if config.IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db(bind=None):
    """Bring the schema to the latest migration. Safe to call from every service at startup: on Postgres the run is
    serialized with an advisory lock, and a database created by an earlier build (tables but no migration history)
    is stamped at the baseline first."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text

    cfg = Config()
    cfg.set_main_option("script_location", str(config.ROOT / "migrations"))
    eng = bind or engine
    with eng.begin() as conn:
        if eng.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(7300101)"))
        tables = set(inspect(conn).get_table_names())
        cfg.attributes["connection"] = conn
        if "programs" in tables and "alembic_version" not in tables:
            command.stamp(cfg, "0001")
        command.upgrade(cfg, "head")


@contextmanager
def session():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


_prog_lock = _th.RLock()


@contextmanager
def locked(program_id: int):
    """A session that holds the Program's lock for its whole transaction, so read-modify-write on records
    (assets, tickets) never loses an update when several workers and reviewers act at once.
    Postgres: transaction-scoped advisory lock. SQLite (single process): a process-wide lock."""
    if config.IS_SQLITE:
        with _prog_lock, session() as s:
            yield s
    else:
        with session() as s:
            s.execute(_text("SELECT pg_advisory_xact_lock(:k)"), {"k": 920300000 + int(program_id)})
            yield s


# ---------------------------------------------------------------- record helpers
def get_record(s, program_id: int, kind: str, key: str = "main"):
    return s.execute(select(Record).where(Record.program_id == program_id, Record.kind == kind, Record.key == key)).scalar_one_or_none()


def put_record(s, program_id: int, kind: str, key: str, data: dict, status: str = "", bump: bool = False):
    r = get_record(s, program_id, kind, key)
    if r is None:
        r = Record(program_id=program_id, kind=kind, key=key, data=data, status=status, version=1)
        s.add(r)
    else:
        r.data = data
        if status:
            r.status = status
        if bump:
            r.version = (r.version or 1) + 1
    s.flush()
    return r


def list_records(s, program_id: int, kind: str):
    return list(s.execute(select(Record).where(Record.program_id == program_id, Record.kind == kind).order_by(Record.id)).scalars())


def log(s, program_id: int, actor: str, stage: str, message: str):
    s.add(Event(program_id=program_id, actor=actor, stage=stage, message=message))


def log_api(program_id, service, mode, method, path, purpose, status="200", ms=0):
    try:
        with session() as s:
            s.add(ApiCall(program_id=program_id, service=service, mode=mode, method=method, path=path[:300], purpose=purpose[:200], status=str(status), ms=ms))
    except Exception:
        _log.warning("could not record API call", exc_info=True)
