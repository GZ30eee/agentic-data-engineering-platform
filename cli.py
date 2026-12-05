"""Command line interface:  python cli.py <command>

  init-db | generate [--rows N] | run | status | proposals | show <id> | approve <id> | reject <id>
  execute | report <run_id> | monitor
"""
from __future__ import annotations

import argparse
import json

from core.config import ensure_dirs
from pipeline import orchestrator as orch
from warehouse import repo
from warehouse.db import init_db


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cli.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    g = sub.add_parser("generate"); g.add_argument("--rows", type=int, default=2000)
    g.add_argument("--name", default="sales_sample.csv")
    sub.add_parser("run"); sub.add_parser("status"); sub.add_parser("proposals")
    sub.add_parser("execute"); sub.add_parser("monitor")
    for c in ("show", "approve", "reject"):
        p = sub.add_parser(c); p.add_argument("id", type=int)
        if c != "show":
            p.add_argument("--by", default="cli-user")
    r = sub.add_parser("report"); r.add_argument("run_id")
    a = ap.parse_args(argv)

    init_db()
    if a.cmd == "init-db":
        print("database initialised")
    elif a.cmd == "generate":
        from scripts.generate_sample_data import generate
        print("wrote", generate(ensure_dirs().incoming_dir / a.name, a.rows))
    elif a.cmd == "run":
        print(json.dumps(orch.run_all(), indent=2, default=str))
    elif a.cmd == "status":
        print(json.dumps(repo.stats(), indent=2, default=str))
        for run in repo.list_runs(10):
            print(f"{run['run_id'][:8]}  {run['status']:<18} {run['file_name']}  {run.get('message') or ''}")
    elif a.cmd == "proposals":
        for p in repo.list_proposals(limit=50):
            print(f"#{p['id']:<3} {p['status']:<9} {p['kind']:<9} risk={p['risk']:<4} {p['file_name']}")
    elif a.cmd == "show":
        p = repo.get_proposal(a.id)
        print(json.dumps(p, indent=2, default=str) if p else "not found")
    elif a.cmd == "approve":
        print(json.dumps(orch.approve_proposal(a.id, a.by), indent=2, default=str))
    elif a.cmd == "reject":
        print(json.dumps(orch.reject_proposal(a.id, a.by, "rejected via CLI"), indent=2))
    elif a.cmd == "execute":
        print(json.dumps(orch.execute_approved(), indent=2, default=str))
    elif a.cmd == "monitor":
        print(f"diagnosed {orch.monitor_failed_runs()} failed runs")
    elif a.cmd == "report":
        rep = repo.get_report(a.run_id)
        print(rep["report_md"] if rep else "no report")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
