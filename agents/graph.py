"""LangGraph workflows.

analysis graph :  inspect -> profile -> anomalies -> plan -> generate_sql -> validate -> propose
execution graph:  execute -> verify -> report            (only after approval)

Splitting the graph at the approval gate is the human-in-the-loop checkpoint: the analysis graph
ends by persisting a *proposal*; the execution graph runs later, from that stored proposal."""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from agents import data_quality_agent, pipeline_monitor_agent, tools
from core.events import log_event
from core.notify import notify
from core.util import utcnow
from storage import object_store
from warehouse import repo


class AnalysisState(TypedDict, total=False):
    run_id: str
    source_file: str
    inspection: dict
    profile: dict
    anomalies: dict
    plan: dict
    steps: list
    validation_errors: list
    proposal_id: int
    status: str


class ExecutionState(TypedDict, total=False):
    run_id: str
    source_file: str
    proposal_id: int
    plan: dict
    steps: list
    result: dict
    error: Any
    status: str


# ====================================================================== analysis graph
def n_inspect(s: AnalysisState) -> dict:
    repo.update_run(s["run_id"], status="analyzing")
    info = tools.inspect_dataset(s["source_file"])
    log_event(s["run_id"], "inspect_dataset", f"{info['rows']} rows, columns {info['columns']}")
    return {"inspection": info}


def n_profile(s: AnalysisState) -> dict:
    p = tools.profile_data(s["source_file"])
    log_event(s["run_id"], "profile_data",
              f"quality score {p['quality_score']}; issues {p['issue_counts']}")
    return {"profile": p}


def n_anomalies(s: AnalysisState) -> dict:
    a = tools.detect_anomalies(s["source_file"])
    log_event(s["run_id"], "detect_anomalies", f"{a['total_flagged']} anomalous values flagged", a["counts"])
    return {"anomalies": a}


def n_plan(s: AnalysisState) -> dict:
    plan = data_quality_agent.build_plan(s["profile"], s["anomalies"])
    log_event(s["run_id"], "data_quality_agent",
              f"Plan by {plan['planner']}: {len(plan['actions'])} actions, risk {plan['risk']}",
              {"price_strategy": plan["price_strategy"], "rationale": plan["rationale"]})
    return {"plan": plan}


def n_sql(s: AnalysisState) -> dict:
    steps = tools.generate_sql(s["plan"])
    log_event(s["run_id"], "generate_sql", f"{len(steps)} steps / "
              f"{sum(len(x['statements']) for x in steps)} statements generated")
    return {"steps": steps}


def n_validate(s: AnalysisState) -> dict:
    v = tools.validate_sql(s["steps"])
    log_event(s["run_id"], "validate_sql", "SQL passed safety validation" if v.ok
              else f"SQL REJECTED: {v.errors}", level="info" if v.ok else "error")
    return {"validation_errors": v.errors}


def route_after_validate(s: AnalysisState) -> str:
    return "propose" if not s.get("validation_errors") else "unsafe"


def n_unsafe(s: AnalysisState) -> dict:
    exc = tools.UnsafeSQLError("; ".join(s["validation_errors"]))
    pipeline_monitor_agent.handle_failure(s["run_id"], s["source_file"], exc, "validate_sql")
    return {"status": "failed"}


def n_propose(s: AnalysisState) -> dict:
    plan, run_id, name = s["plan"], s["run_id"], s["source_file"]
    auto = not plan["requires_approval"]
    pid = repo.create_proposal(
        run_id, name, "transform", plan, s["steps"], plan["rationale"], plan["risk"],
        status="approved" if auto else "pending", decided_by="policy:auto" if auto else None)
    report = tools.generate_report(run_id, name, s["profile"], s["anomalies"], plan,
                                   status="approved" if auto else "awaiting approval")
    repo.upsert_report(run_id, name, score_before=s["profile"]["quality_score"],
                       profile_json=_j(s["profile"]), anomalies_json=_j(s["anomalies"]),
                       plan_json=_j(plan), report_md=report)
    status = "approved" if auto else "awaiting_approval"
    repo.update_run(run_id, status=status, quality_before=s["profile"]["quality_score"],
                    rows_in=s["profile"]["rows"],
                    message=("Auto-approved by policy" if auto else "Waiting for human approval"))
    log_event(run_id, "propose", f"Proposal #{pid} created - "
              f"{'auto-approved by policy' if auto else 'APPROVAL REQUIRED'}", {"proposal_id": pid})
    if not auto:
        notify(f"Approval needed: {name}",
               f"{plan['estimated_rows_affected']} of {s['profile']['rows']} rows affected "
               f"({plan['risk']} risk). Proposal #{pid}.", run_id)
    return {"proposal_id": pid, "status": status}


def _j(obj):
    from core.util import jdumps
    return jdumps(obj)


def build_analysis_graph():
    g = StateGraph(AnalysisState)
    for name, fn in [("inspect", n_inspect), ("profile", n_profile), ("anomalies", n_anomalies),
                     ("plan", n_plan), ("generate_sql", n_sql), ("validate", n_validate),
                     ("propose", n_propose), ("unsafe", n_unsafe)]:
        g.add_node(name, fn)
    g.set_entry_point("inspect")
    g.add_edge("inspect", "profile")
    g.add_edge("profile", "anomalies")
    g.add_edge("anomalies", "plan")
    g.add_edge("plan", "generate_sql")
    g.add_edge("generate_sql", "validate")
    g.add_conditional_edges("validate", route_after_validate, {"propose": "propose", "unsafe": "unsafe"})
    g.add_edge("propose", END)
    g.add_edge("unsafe", END)
    return g.compile()


def run_analysis(run_id: str, source_file: str) -> AnalysisState:
    return build_analysis_graph().invoke({"run_id": run_id, "source_file": source_file})


# ====================================================================== execution graph
def x_execute(s: ExecutionState) -> dict:
    repo.update_run(s["run_id"], status="executing")
    try:
        res = tools.execute_pipeline(s["source_file"], s["steps"], s["plan"].get("price_strategy", "quarantine"))
    except Exception as exc:                       # noqa: BLE001 - route to the failure node
        return {"error": exc}
    log_event(s["run_id"], "execute_pipeline",
              f"Committed: {res['rows_clean']} clean, {res['rows_quarantined']} quarantined, "
              f"{res['imputed_prices']} prices imputed", res["quarantine_reasons"])
    return {"result": res}


def route_after_execute(s: ExecutionState) -> str:
    return "fail" if s.get("error") else "verify"


def x_verify(s: ExecutionState) -> dict:
    v = tools.verify_output(s["source_file"], s["result"]["rows_in"])
    log_event(s["run_id"], "verify_output", "Post-commit verification " + ("PASSED" if v["ok"] else "FAILED"),
              v["checks"], level="info" if v["ok"] else "error")
    if not v["ok"]:
        return {"error": tools.VerificationError(f"post-commit verification failed: {v['checks']}")}
    return {"result": {**s["result"], "verification": v}}


def route_after_verify(s: ExecutionState) -> str:
    return "fail" if s.get("error") else "report"


def x_report(s: ExecutionState) -> dict:
    rep = repo.get_report(s["run_id"]) or {}
    profile, anomalies = rep.get("profile") or {}, rep.get("anomalies") or {}
    res = s["result"]
    text = tools.generate_report(s["run_id"], s["source_file"], profile, anomalies, s["plan"], res,
                                 status="succeeded")
    from core.util import jdumps
    repo.upsert_report(s["run_id"], s["source_file"], score_after=res["verification"]["score_after"],
                       result_json=jdumps(res), report_md=text)
    repo.update_run(s["run_id"], status="succeeded", finished_at=utcnow(), rows_in=res["rows_in"],
                    rows_clean=res["rows_clean"], rows_quarantined=res["rows_quarantined"],
                    quality_after=res["verification"]["score_after"], message="Loaded and verified")
    repo.set_proposal_status(s["proposal_id"], "executed")
    object_store.export_clean(s["source_file"])
    object_store.archive_incoming(s["source_file"])
    notify(f"Pipeline succeeded: {s['source_file']}",
           f"{res['rows_clean']} rows loaded, {res['rows_quarantined']} quarantined.", s["run_id"])
    return {"status": "succeeded"}


def x_fail(s: ExecutionState) -> dict:
    repo.set_proposal_status(s["proposal_id"], "failed")
    run = repo.get_run(s["run_id"]) or {}
    pipeline_monitor_agent.handle_failure(s["run_id"], s["source_file"], s["error"], "execute",
                                          attempt=run.get("attempt") or 1)
    return {"status": "failed"}


def build_execution_graph():
    g = StateGraph(ExecutionState)
    for name, fn in [("execute", x_execute), ("verify", x_verify), ("report", x_report), ("fail", x_fail)]:
        g.add_node(name, fn)
    g.set_entry_point("execute")
    g.add_conditional_edges("execute", route_after_execute, {"verify": "verify", "fail": "fail"})
    g.add_conditional_edges("verify", route_after_verify, {"report": "report", "fail": "fail"})
    g.add_edge("report", END)
    g.add_edge("fail", END)
    return g.compile()


def run_execution(proposal: dict) -> ExecutionState:
    return build_execution_graph().invoke({
        "run_id": proposal["run_id"], "source_file": proposal["file_name"],
        "proposal_id": proposal["id"], "plan": proposal["plan"], "steps": proposal["sql"]})
