"""Small data-access layer for the operational (metadata) tables."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import insert, select, text, update

from core.util import jdumps, jloads, utcnow
from warehouse.db import agent_events, dq_reports, get_engine, pipeline_runs, proposals

IN_FLIGHT = ("ingesting", "ingested", "analyzing", "awaiting_approval", "approved",
             "executing", "failed")


def _rows(sql: str, **params) -> list[dict]:
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]


# ------------------------------------------------------------------ runs
def create_run(file_name: str, attempt: int = 1) -> str:
    run_id = str(uuid.uuid4())
    with get_engine().begin() as conn:
        conn.execute(insert(pipeline_runs).values(
            run_id=run_id, file_name=file_name, status="ingesting",
            attempt=attempt, started_at=utcnow()))
    return run_id


def update_run(run_id: str, **fields: Any) -> None:
    with get_engine().begin() as conn:
        conn.execute(update(pipeline_runs).where(pipeline_runs.c.run_id == run_id).values(**fields))


def get_run(run_id: str) -> dict | None:
    rows = _rows("SELECT * FROM pipeline_runs WHERE run_id = :r", r=run_id)
    return rows[0] if rows else None


def list_runs(limit: int = 100) -> list[dict]:
    return _rows("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT :n", n=limit)


def in_flight_files() -> set[str]:
    """Files whose most recent run is not finished (so the scanner must skip them)."""
    latest: dict[str, str] = {}
    for r in _rows("SELECT file_name, status FROM pipeline_runs ORDER BY id"):
        latest[r["file_name"]] = r["status"]
    return {f for f, s in latest.items() if s in IN_FLIGHT}


def failed_runs_without_proposal() -> list[dict]:
    return _rows("""SELECT r.* FROM pipeline_runs r
                    WHERE r.status = 'failed'
                      AND NOT EXISTS (SELECT 1 FROM proposals p WHERE p.run_id = r.run_id)
                    ORDER BY r.id""")


# ------------------------------------------------------------------ reports
def upsert_report(run_id: str, file_name: str | None = None, **fields: Any) -> None:
    with get_engine().begin() as conn:
        exists = conn.execute(select(dq_reports.c.id).where(dq_reports.c.run_id == run_id)).first()
        fields["updated_at"] = utcnow()
        if exists:
            conn.execute(update(dq_reports).where(dq_reports.c.run_id == run_id).values(**fields))
        else:
            conn.execute(insert(dq_reports).values(
                run_id=run_id, file_name=file_name, created_at=utcnow(), **fields))


def get_report(run_id: str) -> dict | None:
    rows = _rows("SELECT * FROM dq_reports WHERE run_id = :r", r=run_id)
    if not rows:
        return None
    r = rows[0]
    for k in ("profile_json", "anomalies_json", "plan_json", "result_json"):
        r[k.replace("_json", "")] = jloads(r.pop(k))
    return r


def list_reports(limit: int = 50) -> list[dict]:
    return _rows("""SELECT run_id, file_name, created_at, score_before, score_after
                    FROM dq_reports ORDER BY id DESC LIMIT :n""", n=limit)


# ------------------------------------------------------------------ proposals
def create_proposal(run_id: str, file_name: str, kind: str, plan: dict, sql_steps: list | None,
                    rationale: str, risk: str, status: str = "pending",
                    decided_by: str | None = None) -> int:
    with get_engine().begin() as conn:
        res = conn.execute(insert(proposals).values(
            run_id=run_id, file_name=file_name, kind=kind, status=status, risk=risk,
            created_at=utcnow(), decided_at=utcnow() if status != "pending" else None,
            decided_by=decided_by, rationale=rationale, plan_json=jdumps(plan),
            sql_json=jdumps(sql_steps) if sql_steps is not None else None))
        return int(res.inserted_primary_key[0])


def _decode_proposal(p: dict) -> dict:
    p["plan"] = jloads(p.pop("plan_json", None), {})
    p["sql"] = jloads(p.pop("sql_json", None), [])
    return p


def get_proposal(pid: int) -> dict | None:
    rows = _rows("SELECT * FROM proposals WHERE id = :i", i=pid)
    return _decode_proposal(rows[0]) if rows else None


def list_proposals(status: str | None = None, limit: int = 100) -> list[dict]:
    if status:
        rows = _rows("SELECT * FROM proposals WHERE status = :s ORDER BY id DESC LIMIT :n",
                     s=status, n=limit)
    else:
        rows = _rows("SELECT * FROM proposals ORDER BY id DESC LIMIT :n", n=limit)
    return [_decode_proposal(r) for r in rows]


def set_proposal_status(pid: int, status: str, by: str | None = None, note: str | None = None) -> None:
    values: dict[str, Any] = {"status": status}
    if status in ("approved", "rejected"):
        values.update(decided_at=utcnow(), decided_by=by, decision_note=note)
    with get_engine().begin() as conn:
        conn.execute(update(proposals).where(proposals.c.id == pid).values(**values))


# ------------------------------------------------------------------ events
def add_event(run_id: str | None, node: str, message: str, detail: Any = None, level: str = "info") -> None:
    with get_engine().begin() as conn:
        conn.execute(insert(agent_events).values(
            ts=utcnow(), run_id=run_id, node=node, level=level, message=message,
            detail_json=jdumps(detail) if detail is not None else None))


def list_events(run_id: str | None = None, limit: int = 200) -> list[dict]:
    if run_id:
        rows = _rows("SELECT * FROM agent_events WHERE run_id = :r ORDER BY id DESC LIMIT :n",
                     r=run_id, n=limit)
    else:
        rows = _rows("SELECT * FROM agent_events ORDER BY id DESC LIMIT :n", n=limit)
    for r in rows:
        r["detail"] = jloads(r.pop("detail_json", None))
    return rows


# ------------------------------------------------------------------ stats
def stats() -> dict:
    s = _rows("""SELECT COUNT(*) AS runs,
                   SUM(CASE WHEN status='succeeded' THEN 1 ELSE 0 END) AS succeeded,
                   SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN status='awaiting_approval' THEN 1 ELSE 0 END) AS awaiting_approval,
                   COALESCE(SUM(rows_in),0) AS rows_in,
                   COALESCE(SUM(rows_clean),0) AS rows_clean,
                   COALESCE(SUM(rows_quarantined),0) AS rows_quarantined,
                   AVG(quality_before) AS avg_quality_before,
                   AVG(quality_after) AS avg_quality_after
                 FROM pipeline_runs""")[0]
    s = {k: (0 if v is None and k in ("succeeded", "failed", "awaiting_approval") else v)
         for k, v in s.items()}
    s["pending_proposals"] = _rows("SELECT COUNT(*) AS n FROM proposals WHERE status='pending'")[0]["n"]
    s["clean_rows_in_warehouse"] = _rows("SELECT COUNT(*) AS n FROM clean_sales")[0]["n"]
    s["quarantine_rows_in_warehouse"] = _rows("SELECT COUNT(*) AS n FROM quarantine_sales")[0]["n"]
    return s
