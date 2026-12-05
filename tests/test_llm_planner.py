"""LLM integration tested against a fake Ollama server (no model needed)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agents import data_quality_agent
from pipeline import orchestrator as orch
from warehouse import repo


def make_server(reply):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _send(self, obj):
            body = json.dumps(obj).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def do_GET(self):
            self._send({"models": [{"name": "llama3.2:3b"}]})
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self._send({"message": {"content": reply}})
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture()
def fake_ollama(monkeypatch):
    servers = []
    def start(reply):
        srv = make_server(reply); servers.append(srv)
        monkeypatch.setenv("LLM_ENABLED", "true")
        monkeypatch.setenv("OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    yield start
    for s in servers: s.shutdown()


def test_llm_decision_used_but_guardrails_enforced(messy_csv, fake_ollama):
    # The model tries to be sneaky: wants to quarantine prices and mentions skipping actions.
    fake_ollama(json.dumps({"price_strategy": "quarantine", "severity": "high",
                            "rationale": "Too many bad rows.", "actions": []}))
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    plan = repo.list_proposals("pending")[0]["plan"]
    assert plan["planner"].startswith("ollama:")
    assert plan["price_strategy"] == "quarantine" and plan["risk"] == "high"
    assert "duplicate_transactions" in plan["actions"]            # guardrail: code decides coverage
    assert plan["rationale"] == "Too many bad rows."


def test_garbage_llm_output_falls_back_to_rules(messy_csv, fake_ollama):
    fake_ollama("this is not json")
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    assert repo.list_proposals("pending")[0]["plan"]["planner"] == "rules"


def test_invalid_strategy_rejected(messy_csv, fake_ollama):
    fake_ollama(json.dumps({"price_strategy": "DROP TABLE clean_sales", "severity": "low", "rationale": "x"}))
    rid = orch.ingest_file(messy_csv)
    orch.analyze_run(rid)
    assert repo.list_proposals("pending")[0]["plan"]["planner"] == "rules"
