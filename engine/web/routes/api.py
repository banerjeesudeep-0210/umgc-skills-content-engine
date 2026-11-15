"""JSON API (read-only)."""

from __future__ import annotations

from fastapi import APIRouter

from ...db import Event, Gate, Job, Program, list_records, session

router = APIRouter()


@router.get("/api/programs/{pid}")
def api_program(pid: int):
    with session() as s:
        p = s.get(Program, pid)
        gates = [{"gate": g.gate_key, "label": g.label, "status": g.status, "owner": g.owner_role} for g in s.query(Gate).filter(Gate.program_id == pid, Gate.status == "pending")]
        return {"id": p.id, "name": p.name, "stage": p.stage, "status": p.status, "release": p.release_version, "pending_gates": gates}


@router.get("/api/programs/{pid}/records/{kind}")
def api_records(pid: int, kind: str):
    with session() as s:
        return [{"key": r.key, "status": r.status, "version": r.version, "data": r.data} for r in list_records(s, pid, kind)]


@router.get("/api/programs/{pid}/pulse")
def api_pulse(pid: int):
    """Lightweight poll so pages can show progress without a reload."""
    with session() as s:
        p = s.get(Program, pid)
        last = s.query(Event).filter(Event.program_id == pid).order_by(Event.id.desc()).first()
        return {
            "stage": p.stage,
            "status": p.status,
            "jobs": s.query(Job).filter(Job.program_id == pid, Job.status.in_(["queued", "running"])).count(),
            "last_event": last.id if last else 0,
        }
