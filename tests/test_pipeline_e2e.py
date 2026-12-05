import json

from sqlalchemy import text

from pipeline import orchestrator as orch
from warehouse import repo
from warehouse.db import get_engine


def q(sql, **p):
    with get_engine().connect() as c:
        return c.execute(text(sql), p).fetchall()


def test_full_flow_with_approval(messy_csv):
    assert [p.name for p in orch.scan_incoming()] == ["messy.csv"]
    rid = orch.ingest_file(messy_csv)
    assert q("SELECT COUNT(*) FROM raw_sales")[0][0] == 10
    res = orch.analyze_run(rid)
    assert res["status"] == "awaiting_approval"
    assert orch.scan_incoming() == []                       # in-flight files are not re-processed
    assert q("SELECT COUNT(*) FROM clean_sales")[0][0] == 0  # nothing executed before approval

    prop = repo.list_proposals("pending")[0]
    assert prop["plan"]["requires_approval"] and "duplicate_transactions" in prop["plan"]["actions"]
    out = orch.approve_proposal(prop["id"], "tester")
    assert out["status"] == "succeeded"

    clean = q("SELECT transaction_id, unit_price, transaction_date, country FROM clean_sales ORDER BY transaction_id")
    ids = [r[0] for r in clean]
    assert ids == ["T1", "T3", "T9"]                        # duplicates/invalid rows removed
    prices = {r[0]: r[1] for r in clean}
    assert prices["T3"] == 1200.5                           # '$1,200.50' parsed
    assert dict((r[0], r[2]) for r in clean)["T3"] == "2026-01-05"
    reasons = dict(q("SELECT reason, COUNT(*) FROM quarantine_sales GROUP BY reason"))
    assert reasons == {"missing_customer_id": 1, "missing_transaction_id": 1, "invalid_dates": 1,
                       "invalid_quantity": 1, "invalid_price": 1, "duplicate_transactions": 1,
                       "missing_price": 1}       # 10% missing prices > 5% -> agent chooses quarantine
    run = repo.get_run(rid)
    assert run["status"] == "succeeded" and run["rows_clean"] == 3 and run["quality_after"] == 100.0
    assert (messy_csv.parent.parent / "archive" / "messy.csv").exists()      # archived
    assert "Verification" in repo.get_report(rid)["report_md"]
    assert q("SELECT COUNT(*) FROM stg_sales")[0][0] == 0


def test_rerun_is_idempotent(messy_csv, env):
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    orch.approve_proposal(repo.list_proposals("pending")[0]["id"])
    n1 = q("SELECT COUNT(*) FROM clean_sales")[0][0]
    (env / "incoming" / "messy.csv").write_text((env / "archive" / "messy.csv").read_text())  # same file again
    rid2 = orch.ingest_file(env / "incoming" / "messy.csv")
    orch.analyze_run(rid2)
    orch.approve_proposal(repo.list_proposals("pending")[0]["id"])
    assert q("SELECT COUNT(*) FROM clean_sales")[0][0] == n1


def test_reject_moves_file(messy_csv, env):
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    orch.reject_proposal(repo.list_proposals("pending")[0]["id"], "tester", "looks wrong")
    assert repo.get_run(rid)["status"] == "rejected"
    assert (env / "rejected" / "messy.csv").exists()
    assert q("SELECT COUNT(*) FROM clean_sales")[0][0] == 0


def test_auto_approve_low_risk(env, monkeypatch):
    monkeypatch.setenv("AUTO_APPROVE_LOW_RISK", "true")
    from scripts.generate_sample_data import generate
    p = generate(env / "incoming" / "clean.csv", rows=300, messy=False)     # perfect data -> no actions
    rid = orch.ingest_file(p)
    orch.analyze_run(rid)
    assert repo.get_run(rid)["status"] == "approved"
    orch.execute_approved()
    assert repo.get_run(rid)["status"] == "succeeded" and repo.get_run(rid)["rows_clean"] == 300


def test_verification_failure_rolls_back(messy_csv, monkeypatch):
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    prop = repo.list_proposals("pending")[0]
    # Sabotage: tamper with stored SQL so the load step is dropped -> reconciliation fails.
    steps = [s for s in prop["sql"] if s["name"] != "load_clean"]
    from sqlalchemy import update
    from warehouse.db import proposals
    with get_engine().begin() as c:
        c.execute(update(proposals).where(proposals.c.id == prop["id"]).values(sql_json=json.dumps(steps)))
    out = orch.approve_proposal(prop["id"])
    assert out["status"] == "failed"
    assert q("SELECT COUNT(*) FROM clean_sales")[0][0] == 0 and q("SELECT COUNT(*) FROM quarantine_sales")[0][0] == 0
    assert repo.get_run(rid)["status"] == "failed"


def test_unsafe_stored_sql_is_never_executed(messy_csv):
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    prop = repo.list_proposals("pending")[0]
    steps = prop["sql"] + [{"name": "evil", "description": "x", "statements": ["DROP TABLE raw_sales"]}]
    from sqlalchemy import update
    from warehouse.db import proposals
    with get_engine().begin() as c:
        c.execute(update(proposals).where(proposals.c.id == prop["id"]).values(sql_json=json.dumps(steps)))
    assert orch.approve_proposal(prop["id"])["status"] == "failed"
    assert q("SELECT COUNT(*) FROM raw_sales")[0][0] == 10            # raw table survived


def test_small_share_of_missing_prices_is_imputed(env):
    import pandas as pd
    from scripts.generate_sample_data import generate
    p = generate(env / "incoming" / "imp.csv", rows=200, messy=False)
    df = pd.read_csv(p, dtype=str)
    target = df.loc[5, ["product_id", "transaction_id"]].tolist()
    df.loc[5, "unit_price"] = ""                              # 0.5% missing
    df.to_csv(p, index=False)
    rid = orch.ingest_file(p)
    orch.analyze_run(rid)
    prop = repo.list_proposals("pending")[0]
    assert prop["plan"]["price_strategy"] == "impute"
    orch.approve_proposal(prop["id"])
    run = repo.get_run(rid)
    assert run["rows_clean"] == 200 and run["rows_quarantined"] == 0
    price = q("SELECT unit_price FROM clean_sales WHERE transaction_id = :t", t=target[1])[0][0]
    avg = q("SELECT AVG(unit_price) FROM clean_sales WHERE product_id = :p AND transaction_id <> :t",
            p=target[0], t=target[1])[0][0]
    assert abs(price - avg) < 1.0                              # product average
    assert "imputed" in repo.get_report(rid)["report_md"]
