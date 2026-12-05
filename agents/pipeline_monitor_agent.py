"""Pipeline Monitor Agent: detects failed runs, investigates the evidence (traceback + the
run's event log), identifies the likely cause and proposes a CONTROLLED remedy.

Low-risk remedies (a plain retry, a different file encoding) are auto-approved by policy.
Remedies that can change the data (skipping malformed lines) need a human."""
from __future__ import annotations

import traceback

from agents import llm
from core.config import get_settings
from core.events import log_event
from core.notify import notify
from core.util import utcnow
from warehouse import repo


def diagnose(exc_text: str, exc_type: str, options: dict | None, attempt: int) -> dict:
    options = dict(options or {})
    t = f"{exc_type} {exc_text}".lower()
    d = {"category": "unknown", "likely_cause": "Unrecognised failure - needs a human to look.",
         "remedy": None, "risk": "high"}
    if "unicodedecodeerror" in t or "codec can't decode" in t:
        d.update(category="encoding", risk="low",
                 likely_cause="The file is not valid UTF-8 (probably exported from Excel / Windows).",
                 remedy={**options, "encoding": "latin-1"})
    elif "parsererror" in t or "error tokenizing" in t or "expected" in t and "fields" in t:
        d.update(category="malformed_csv", risk="high",
                 likely_cause="Some lines have a different number of fields than the header.",
                 remedy={**options, "on_bad_lines": "skip"})
    elif "schemaerror" in t or "missing required columns" in t:
        d.update(category="schema_mismatch", risk="high", remedy=None,
                 likely_cause="Required columns are missing - the upstream system changed its export.")
    elif "emptydataerror" in t or "emptyfileerror" in t or "no columns to parse" in t:
        d.update(category="empty_file", risk="high", remedy=None,
                 likely_cause="The file is empty or contains only a header.")
    elif any(k in t for k in ("operationalerror", "could not connect", "connection", "timeout", "deadlock",
                              "database is locked")):
        d.update(category="transient_infrastructure", risk="low", remedy=dict(options),
                 likely_cause="A transient database/network problem. A retry is likely to succeed.")
    elif "verificationerror" in t:
        d.update(category="verification_failed", risk="high", remedy=None,
                 likely_cause="Post-load checks failed; the load was rolled back, nothing was written.")
    elif "unsafesqlerror" in t:
        d.update(category="unsafe_sql", risk="high", remedy=None,
                 likely_cause="Generated SQL failed the safety validator and was not executed.")
    if attempt >= get_settings().max_retry_attempts:
        d["remedy"] = None
        d["likely_cause"] += f" (already tried {attempt} times - escalating to a human)"
    return d


def handle_failure(run_id: str, file_name: str, exc: BaseException, stage: str,
                   options: dict | None = None, attempt: int = 1) -> dict:
    """Record a failure, diagnose it and (if there is a remedy) create a retry proposal."""
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    repo.update_run(run_id, status="failed", finished_at=utcnow(),
                    message=f"{stage}: {type(exc).__name__}: {exc}"[:1000], error=tb[-4000:])
    events = repo.list_events(run_id, limit=10)
    diag = diagnose(str(exc), type(exc).__name__, options, attempt)
    explanation = diag["likely_cause"]
    llm_note = llm.chat_text(
        "You are an SRE for a data platform. In at most 2 sentences explain the likely root cause and the "
        "safest next step. Do not invent facts.",
        f"stage={stage}\nerror={type(exc).__name__}: {exc}\ntraceback tail:\n{tb[-1200:]}\n"
        f"recent events: {[e['message'] for e in events]}")
    if llm_note:
        explanation = f"{explanation}\nLLM analysis: {llm_note}"
    log_event(run_id, "pipeline_monitor", f"Diagnosed {diag['category']} at stage '{stage}'",
              {"diagnosis": diag, "explanation": explanation}, level="warning")
    notify(f"Pipeline failure: {file_name}", f"{stage}: {type(exc).__name__}: {exc}\n{explanation}",
           run_id, level="error")

    if diag["remedy"] is not None:
        auto = diag["risk"] == "low"
        pid = repo.create_proposal(
            run_id, file_name, "retry",
            plan={"options": diag["remedy"], "attempt": attempt, "category": diag["category"],
                  "stage": stage},
            sql_steps=None, rationale=explanation, risk=diag["risk"],
            status="approved" if auto else "pending",
            decided_by="policy:auto-retry" if auto else None)
        diag["proposal_id"] = pid
        log_event(run_id, "pipeline_monitor",
                  f"Retry proposal #{pid} {'auto-approved (low risk)' if auto else 'waiting for human approval'}",
                  {"options": diag["remedy"]})
    return diag
