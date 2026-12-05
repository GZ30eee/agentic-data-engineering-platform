"""FastAPI backend exposing the pipeline, the agent's proposals and the results.

Run:  uvicorn api.main:app --reload --port 8000     (docs at /docs)"""
from __future__ import annotations

import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

from agents import llm
from analytics import duckdb_analytics
from core.config import ensure_dirs, get_settings
from pipeline import orchestrator as orch
from warehouse import repo
from warehouse.db import get_engine, init_db

@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Agentic Data Engineering Platform", version="1.0.0", lifespan=lifespan)


class Decision(BaseModel):
    by: str = "dashboard-user"
    note: str | None = None


@app.get("/health")
def health() -> dict:
    ok_db = True
    try:
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:
        ok_db = False
    s = get_settings()
    return {"status": "ok" if ok_db else "degraded", "database": ok_db,
            "llm_available": llm.is_available(), "llm_model": s.ollama_model,
            "auto_approve_low_risk": s.auto_approve_low_risk}


@app.get("/stats")
def stats() -> dict:
    return repo.stats()


@app.get("/runs")
def runs(limit: int = Query(100, le=1000)) -> list[dict]:
    return repo.list_runs(limit)


@app.get("/runs/{run_id}")
def run_detail(run_id: str) -> dict:
    r = repo.get_run(run_id)
    if not r:
        raise HTTPException(404, "run not found")
    return {**r, "events": repo.list_events(run_id, 200)}


@app.get("/reports")
def reports(limit: int = 50) -> list[dict]:
    return repo.list_reports(limit)


@app.get("/reports/{run_id}")
def report(run_id: str) -> dict:
    r = repo.get_report(run_id)
    if not r:
        raise HTTPException(404, "report not found")
    return r


@app.get("/proposals")
def proposals(status: str | None = None, limit: int = 100) -> list[dict]:
    return repo.list_proposals(status, limit)


@app.get("/proposals/{pid}")
def proposal(pid: int) -> dict:
    p = repo.get_proposal(pid)
    if not p:
        raise HTTPException(404, "proposal not found")
    return p


@app.post("/proposals/{pid}/approve")
def approve(pid: int, d: Decision, execute: bool = True) -> dict:
    try:
        return orch.approve_proposal(pid, d.by, d.note, execute=execute)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/proposals/{pid}/reject")
def reject(pid: int, d: Decision) -> dict:
    try:
        return orch.reject_proposal(pid, d.by, d.note)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/files/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    name = re.sub(r"[^A-Za-z0-9_.\-]", "_", Path(file.filename or "upload.csv").name)
    if not name.lower().endswith(".csv"):
        raise HTTPException(400, "only .csv files are accepted")
    dest = ensure_dirs().incoming_dir / name
    dest.write_bytes(await file.read())
    return {"saved": name}


@app.post("/files/sample")
def make_sample(rows: int = Query(2000, ge=100, le=200000), name: str = "sales_sample.csv") -> dict:
    from scripts.generate_sample_data import generate
    name = re.sub(r"[^A-Za-z0-9_.\-]", "_", name)
    path = generate(ensure_dirs().incoming_dir / name, rows)
    return {"saved": path.name, "rows": rows}


@app.post("/pipeline/run")
def run_pipeline() -> dict:
    """Scan incoming -> ingest -> agent analysis -> execute anything already approved."""
    return orch.run_all()


@app.get("/events")
def events(run_id: str | None = None, limit: int = Query(200, le=2000)) -> list[dict]:
    return repo.list_events(run_id, limit)


@app.get("/quarantine")
def quarantine(limit: int = Query(200, le=5000), reason: str | None = None) -> list[dict]:
    sql = "SELECT * FROM quarantine_sales"
    params: dict = {"n": limit}
    if reason:
        sql += " WHERE reason = :r"
        params["r"] = reason
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql + " ORDER BY _quarantined_at DESC LIMIT :n"),
                                              params).mappings().all()]


@app.get("/analytics/summary")
def analytics() -> dict:
    return duckdb_analytics.summary()
