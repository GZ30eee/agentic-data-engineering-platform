import io

import pytest
from fastapi.testclient import TestClient

from api.main import app


@pytest.fixture()
def client(env):
    with TestClient(app) as c:
        yield c


def test_api_flow(client):
    assert client.get("/health").json()["database"] is True
    assert client.post("/files/upload", files={"file": ("x.txt", io.BytesIO(b"a"), "text/plain")}).status_code == 400
    assert client.post("/files/sample?rows=400&name=s.csv").json()["saved"] == "s.csv"
    run = client.post("/pipeline/run").json()
    assert run["analyzed"][0]["status"] == "awaiting_approval"
    pid = client.get("/proposals?status=pending").json()[0]["id"]
    assert client.post(f"/proposals/{pid}/approve", json={"by": "api-test"}).json()["status"] == "succeeded"
    assert client.post(f"/proposals/{pid}/approve", json={"by": "x"}).status_code == 409    # no double execute
    stats = client.get("/stats").json()
    assert stats["succeeded"] == 1 and stats["avg_quality_after"] == 100.0
    rid = client.get("/runs").json()[0]["run_id"]
    assert "Data quality report" in client.get(f"/reports/{rid}").json()["report_md"]
    assert client.get(f"/runs/{rid}").json()["events"]
    assert client.get("/analytics/summary").json()["kpis"]["orders"] > 0
    assert len(client.get("/quarantine?limit=5").json()) == 5
    assert client.get("/runs/nope").status_code == 404
