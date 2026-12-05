"""End-to-end demo with no Docker: SQLite warehouse, rule-based planner (or Ollama if running).

    python -m scripts.demo
"""
from __future__ import annotations

from core.config import ensure_dirs
from pipeline import orchestrator as orch
from scripts.generate_sample_data import generate
from warehouse import repo
from warehouse.db import init_db


def main() -> None:
    init_db()
    s = ensure_dirs()
    path = generate(s.incoming_dir / "sales_demo.csv", rows=3000)
    print(f"1. generated messy file: {path}")
    run_id = orch.ingest_file(path)
    print(f"2. ingested, run {run_id[:8]}")
    print("3. agent analysis:", orch.analyze_run(run_id))
    p = repo.list_proposals("pending")[0]
    print(f"4. proposal #{p['id']} (risk {p['risk']}) rationale:\n   {p['rationale']}")
    print("   steps:", [st["name"] for st in p["sql"]])
    print("5. approving & executing ...")
    print("  ", orch.approve_proposal(p["id"], "demo-user"))
    print("\n" + repo.get_report(run_id)["report_md"])
    print(repo.stats())


if __name__ == "__main__":
    main()
