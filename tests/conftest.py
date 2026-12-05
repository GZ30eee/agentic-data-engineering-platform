import pytest

from warehouse.db import init_db, reset_engines


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_ENABLED", "false")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AUTO_APPROVE_LOW_RISK", raising=False)
    monkeypatch.delenv("MINIO_ENDPOINT", raising=False)
    reset_engines()
    init_db()
    yield tmp_path
    reset_engines()


MESSY = """transaction_id,customer_id,product_id,product_name,quantity,unit_price,transaction_date,country
T1,C1,P1,Mouse,2,10.00,2026-01-05,india
T2,,P1,Mouse,1,10.00,2026-01-06,india
T3,C3,P2,Keyboard,1,"$1,200.50",05/01/2026,germany
T3,C3,P2,Keyboard,1,"$1,200.50",05/01/2026,germany
T4,C4,P1,Mouse,1,,07 Jan 2026,india
T5,C5,P1,Mouse,1,10.00,not a date,india
T6,C6,P1,Mouse,0,10.00,2026-01-08,india
T7,C7,P1,Mouse,1,-5,2026-01-08,india
,C8,P1,Mouse,1,10,2026-01-08,india
T9,C9,P1,Mouse,1,10.00,2026-01-09,india
"""


@pytest.fixture()
def messy_csv(env):
    p = env / "incoming" / "messy.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(MESSY)
    return p
