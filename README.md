# Agentic Data Engineering Platform

An AI agent that watches for new sales files, profiles them, **proposes** a fix, waits for a human
to approve, executes it **atomically**, verifies the result and reports. 100% free / open source.

```
CSV / API / DB ─► data/incoming ─► raw_sales ─► [ LangGraph agent ] ─► PROPOSAL ─► human approves
                     (MinIO raw/)               inspect→profile→anomalies        (dashboard/API/CLI)
                                                →plan→SQL→validate                      │
 dashboard ◄─ FastAPI ◄─ clean_sales / quarantine_sales ◄─ execute→verify→report ◄──────┘
                                  └─► dbt marts (analytics schema)
 Airflow schedules the whole thing every 5 min · Ollama = local LLM · failures → monitor agent
```

## Quick start A: no Docker (2 minutes, SQLite, rule-based planner)

```bash
pip install -r requirements-dev.txt
make test            # 32 tests
make demo            # generate messy data → agent analysis → approve → clean load → report
make api             # terminal 1 → http://localhost:8000/docs
make dashboard       # terminal 2 → http://localhost:8501   (Operate → generate sample → Run → Approvals)
```
CLI alternative: `python cli.py generate && python cli.py run && python cli.py proposals && python cli.py approve 1`

## Quick start B: full stack (Postgres, MinIO, Ollama, Airflow, dbt)

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec ollama ollama pull llama3.2:3b      # one-time, ~2 GB
```
| Service | URL | Login |
|---|---|---|
| Dashboard | http://localhost:8501 | – |
| API docs | http://localhost:8000/docs | – |
| Airflow | http://localhost:8080 | admin / admin |
| MinIO console | http://localhost:9001 | minioadmin / minioadmin |

Drop a CSV into `data/incoming/` (or use the dashboard). Airflow picks it up within 5 minutes
(or trigger the `sales_pipeline` DAG), the agent creates a proposal, you approve it in the dashboard.
Without the Ollama model the system transparently falls back to the rule-based planner.

## How the agent works (and what it is NOT allowed to do)

| Tool (agents/tools.py) | Purpose |
|---|---|
| `inspect_dataset` `profile_data` `detect_anomalies` | read-only analysis |
| `generate_sql` → `validate_sql` | vetted SQL templates + safety validator |
| `execute_pipeline` | stage → apply SQL → **verify inside the transaction** → commit (else rollback) |
| `verify_output` `generate_report` | independent re-check; explain what happened |

Design decisions that matter in an interview:
* **The LLM never writes SQL.** It picks a strategy for the one ambiguous decision (impute vs quarantine
  missing prices), rates severity and writes the rationale. Code guarantees every detected problem gets
  a remediation step, renders SQL from templates, and scores risk. Garbage / hostile LLM output is ignored
  (tested against a fake Ollama server).
* **Safety validator** (`transformations/validate_data.py`): only INSERT/DELETE/UPDATE on 3 tables,
  no DDL, no stacked statements, no comments, scoped deletes. Re-run at execution time, so tampering with
  stored SQL is caught (tested). `raw_sales` is immutable.
* **Human-in-the-loop**: the analysis graph ends by persisting a proposal; the execution graph only runs
  after approval. `AUTO_APPROVE_LOW_RISK=true` lets changes touching ≤5% of rows run unattended.
* **Atomic + idempotent**: re-processing a file replaces its earlier output; a failed verification rolls back.
* **Monitor agent** (`agents/pipeline_monitor_agent.py`): classifies failures (encoding, malformed CSV,
  schema change, transient DB…), auto-retries low-risk ones (e.g. `latin-1`), asks a human for risky ones
  (skipping malformed lines) and escalates after `MAX_RETRY_ATTEMPTS`.
* Anomalies (outliers) are **flagged, never deleted** – a huge order may be legitimate.

## Layout
```
airflow/dags/sales_pipeline.py   scheduled orchestration (external-python tasks)
agents/      tools · graph (LangGraph) · data_quality_agent · sql_generator_agent · pipeline_monitor_agent · llm
ingestion/   csv · api · database ingestion          quality/   profiling · anomaly_detection
transformations/  clean_data · sql_templates · validate_data · dbt_project/ (staging + 4 marts + tests)
warehouse/   db.py (schema, source of truth) · schema.sql (generated Postgres DDL) · repo.py
pipeline/orchestrator.py         one implementation used by Airflow, API and CLI
storage/     local lifecycle + MinIO     analytics/  DuckDB queries
api/main.py  FastAPI                     dashboard/app.py  Streamlit (8 pages)
scripts/     sample data + demo          tests/  32 tests
```

## Configuration (.env)
`DATABASE_URL` (default SQLite) · `OLLAMA_URL/OLLAMA_MODEL/LLM_ENABLED` · `AUTO_APPROVE_LOW_RISK` ·
`LOW_RISK_THRESHOLD_PCT` · `DATE_DAYFIRST` (05/12/2026 = 5 Dec) · `MINIO_*` · `NOTIFY_WEBHOOK_URL`.

## Known limits / next steps
* One file is executed at a time (single `stg_sales` working table) – hence `max_active_runs=1`.
* Dedupe keeps the first row per `transaction_id` within a file (no cross-file dedupe yet).
* Data-quality checks are custom pandas (`quality/`) rather than Great Expectations – lighter and fully
  testable; GE could replace `profiling.py` behind the same interface.
* For production: real secrets, auth on the API, Alembic migrations, CeleryExecutor/KubernetesExecutor.
