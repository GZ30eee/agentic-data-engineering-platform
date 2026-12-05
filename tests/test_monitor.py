from pipeline import orchestrator as orch
from agents.pipeline_monitor_agent import diagnose
from warehouse import repo


def test_diagnose_categories():
    assert diagnose("", "UnicodeDecodeError", {}, 1)["remedy"] == {"encoding": "latin-1"}
    assert diagnose("Error tokenizing data", "ParserError", {}, 1)["risk"] == "high"
    d = diagnose("missing required columns", "SchemaError", {}, 1)
    assert d["category"] == "schema_mismatch" and d["remedy"] is None
    assert diagnose("database is locked", "OperationalError", {}, 1)["risk"] == "low"
    assert diagnose("", "UnicodeDecodeError", {}, 3)["remedy"] is None     # attempts exhausted


def test_encoding_failure_auto_recovers(env):
    p = env / "incoming" / "latin.csv"
    body = ("transaction_id,customer_id,product_id,product_name,quantity,unit_price,transaction_date\n"
            "T1,C1,P1,Caf\xe9 Mug,1,5.0,2026-01-05\n")
    p.write_bytes(body.encode("latin-1"))                                   # invalid UTF-8
    assert orch.ingest_file(p) is None                                      # fails...
    run = repo.list_runs()[0]
    assert run["status"] == "failed" and "UnicodeDecodeError" in (run["message"] or "")
    prop = repo.list_proposals()[0]
    assert prop["kind"] == "retry" and prop["status"] == "approved" and prop["decided_by"] == "policy:auto-retry"
    results = orch.execute_approved()                                       # ...controlled retry...
    assert results                                                         # retry ran; file was clean, so
    latest = repo.list_runs()[0]                                           # the plan was auto-approved
    assert latest["attempt"] == 2 and latest["status"] == "succeeded"      # ...and loaded in the same pass
    assert repo.list_runs()[1]["status"] == "failed"                       # history of the failed attempt is kept
    from sqlalchemy import text
    from warehouse.db import get_engine
    with get_engine().connect() as c:
        assert c.execute(text("SELECT product_name FROM clean_sales")).scalar() == "Caf\xe9 Mug"


def test_schema_mismatch_needs_human(env):
    p = env / "incoming" / "bad.csv"
    p.write_text("a,b\n1,2\n")
    assert orch.ingest_file(p) is None
    assert repo.list_proposals() == []                                       # nothing safe to retry
    assert repo.list_runs()[0]["status"] == "failed"
    assert orch.scan_incoming() == []                                        # stays flagged, not reprocessed


def test_risky_retry_waits_for_approval(env):
    p = env / "incoming" / "ragged.csv"
    p.write_text("transaction_id,customer_id,product_id,product_name,quantity,unit_price,transaction_date\n"
                 "T1,C1,P1,Mouse,1,5.0,2026-01-05\nT2,C2,P1,Mouse,1,5.0,2026-01-05,EXTRA,EXTRA\n")
    assert orch.ingest_file(p) is None
    prop = repo.list_proposals()[0]
    assert prop["kind"] == "retry" and prop["status"] == "pending" and prop["risk"] == "high"
    assert orch.execute_approved() == []                                     # not executed without a human
