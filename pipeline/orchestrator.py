"""Glue: file scanning, ingestion, analysis, approval and execution.

These functions are what Airflow tasks, the FastAPI endpoints and the CLI all call, so there
is exactly one implementation of the pipeline."""
from __future__ import annotations

from pathlib import Path

from agents import graph, pipeline_monitor_agent
from core.config import ensure_dirs, get_settings
from core.events import log_event
from ingestion.csv_ingestion import ingest_csv
from storage import object_store
from warehouse import repo
from warehouse.db import init_db


def scan_incoming() -> list[Path]:
    """Detect new files: CSVs in data/incoming whose latest run is not already in flight."""
    init_db()
    busy = repo.in_flight_files()
    files = sorted(p for p in ensure_dirs().incoming_dir.glob("*.csv") if p.name not in busy)
    return files


def ingest_file(path: str | Path, options: dict | None = None, attempt: int = 1) -> str | None:
    """Land a CSV in raw_sales. Returns the run_id, or None if it failed (the monitor agent has
    then already diagnosed it)."""
    init_db()
    path = Path(path)
    run_id = repo.create_run(path.name, attempt)
    log_event(run_id, "detect", f"New file detected: {path.name} (attempt {attempt})", options or {})
    try:
        n = ingest_csv(path, **(options or {}))
        object_store.upload(path, "raw")
        repo.update_run(run_id, status="ingested", rows_in=n)
        log_event(run_id, "ingest", f"Loaded {n} rows into raw_sales")
        return run_id
    except Exception as exc:                        # noqa: BLE001
        pipeline_monitor_agent.handle_failure(run_id, path.name, exc, "ingest", options, attempt)
        return None


def analyze_run(run_id: str) -> dict:
    run = repo.get_run(run_id)
    if not run:
        raise ValueError(f"unknown run {run_id}")
    try:
        state = graph.run_analysis(run_id, run["file_name"])
        return {"run_id": run_id, "file": run["file_name"], "status": state.get("status"),
                "proposal_id": state.get("proposal_id")}
    except Exception as exc:                        # noqa: BLE001
        pipeline_monitor_agent.handle_failure(run_id, run["file_name"], exc, "analysis",
                                              attempt=run.get("attempt") or 1)
        return {"run_id": run_id, "file": run["file_name"], "status": "failed"}


def execute_proposal(proposal_id: int) -> dict:
    p = repo.get_proposal(proposal_id)
    if not p:
        raise ValueError(f"unknown proposal {proposal_id}")
    if p["status"] != "approved":
        raise ValueError(f"proposal {proposal_id} is {p['status']}, not approved")
    if p["kind"] == "retry":
        return _execute_retry(p)
    final = graph.run_execution(p)
    return {"proposal_id": proposal_id, "run_id": p["run_id"], "status": final.get("status")}


def _execute_retry(p: dict) -> dict:
    plan = p["plan"]
    path = get_settings().incoming_dir / p["file_name"]
    repo.set_proposal_status(p["id"], "executed")
    if not path.exists():
        log_event(p["run_id"], "retry", f"Cannot retry: {p['file_name']} no longer in incoming", level="error")
        return {"proposal_id": p["id"], "status": "failed", "error": "file missing"}
    log_event(p["run_id"], "retry", f"Controlled retry with options {plan['options']}")
    run_id = ingest_file(path, plan["options"], attempt=int(plan.get("attempt", 1)) + 1)
    if not run_id:
        return {"proposal_id": p["id"], "status": "failed"}
    return {"proposal_id": p["id"], **analyze_run(run_id)}


def execute_approved(max_rounds: int = 5) -> list[dict]:
    """Execute every approved proposal. Loops because a retry can itself produce a new approved
    proposal (auto-approved transform) - bounded to avoid runaway loops."""
    out: list[dict] = []
    for _ in range(max_rounds):
        approved = sorted(repo.list_proposals("approved"), key=lambda x: x["id"])
        if not approved:
            break
        for p in approved:
            try:
                out.append(execute_proposal(p["id"]))
            except Exception as exc:                # noqa: BLE001
                repo.set_proposal_status(p["id"], "failed")
                log_event(p["run_id"], "execute", f"proposal {p['id']} crashed: {exc}", level="error")
                out.append({"proposal_id": p["id"], "status": "failed", "error": str(exc)})
    return out


def approve_proposal(proposal_id: int, by: str = "human", note: str | None = None,
                     execute: bool = True) -> dict:
    p = repo.get_proposal(proposal_id)
    if not p:
        raise ValueError(f"unknown proposal {proposal_id}")
    if p["status"] != "pending":
        raise ValueError(f"proposal {proposal_id} is {p['status']}, not pending")
    repo.set_proposal_status(proposal_id, "approved", by, note)
    if p["kind"] == "transform":
        repo.update_run(p["run_id"], status="approved", message=f"Approved by {by}")
    log_event(p["run_id"], "approval", f"Proposal #{proposal_id} approved by {by}", {"note": note})
    return execute_proposal(proposal_id) if execute else {"proposal_id": proposal_id, "status": "approved"}


def reject_proposal(proposal_id: int, by: str = "human", note: str | None = None) -> dict:
    p = repo.get_proposal(proposal_id)
    if not p:
        raise ValueError(f"unknown proposal {proposal_id}")
    if p["status"] != "pending":
        raise ValueError(f"proposal {proposal_id} is {p['status']}, not pending")
    repo.set_proposal_status(proposal_id, "rejected", by, note)
    repo.update_run(p["run_id"], status="rejected", message=f"Rejected by {by}: {note or ''}".strip())
    object_store.reject_incoming(p["file_name"])
    log_event(p["run_id"], "approval", f"Proposal #{proposal_id} rejected by {by}", {"note": note})
    return {"proposal_id": proposal_id, "status": "rejected"}


def monitor_failed_runs() -> int:
    """Safety net: diagnose any failed run that has no proposal yet (e.g. crashed elsewhere)."""
    n = 0
    for r in repo.failed_runs_without_proposal():
        exc = RuntimeError(r.get("message") or r.get("error") or "unknown failure")
        pipeline_monitor_agent.handle_failure(r["run_id"], r["file_name"], exc, "monitor",
                                              attempt=r.get("attempt") or 1)
        n += 1
    return n


def run_all() -> dict:
    """scan -> ingest -> analyze -> execute whatever is approved. Used by CLI/API."""
    init_db()
    runs = [r for r in (ingest_file(p) for p in scan_incoming()) if r]
    analyzed = [analyze_run(r) for r in runs]
    executed = execute_approved()
    return {"files_ingested": len(runs), "analyzed": analyzed, "executed": executed}
