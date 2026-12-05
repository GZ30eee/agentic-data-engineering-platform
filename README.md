# Agentic Data Engineering Platform

An AI-powered, human-in-the-loop data engineering platform that automates the end-to-end sales data pipeline — from ingestion and profiling to anomaly detection, SQL-based remediation, validation, and analytics.

The platform uses AI agents to inspect incoming datasets, identify data-quality issues, propose remediation strategies, and execute approved changes safely and atomically.

**Human approval is built into the workflow. Data is never modified by the analysis agent without authorization.**

---

## Architecture

```text
 CSV / API / Database
          |
          v
    data/incoming/
          |
          v
    Raw Data Storage (MinIO)
          |
          v
    LangGraph Agent
          |
          +--> Inspect Dataset
          +--> Profile Data
          +--> Detect Anomalies
          +--> Generate Remediation Plan
          +--> Generate & Validate SQL
          |
          v
    Human Approval
    (Dashboard / API / CLI)
          |
          v
    Execute Approved Pipeline
          |
          +--> Stage Data
          +--> Apply Transformations
          +--> Verify Results
          +--> Commit / Rollback
          |
          v
    Clean Sales / Quarantine Sales
          |
          v
    dbt Analytics Marts
          |
          v
    DuckDB Analytics / Dashboard

 Airflow --> Pipeline Scheduling
 Ollama  --> Local LLM Inference
 Monitor Agent --> Failure Classification & Recovery
```

## Key Features

- **Agentic Data Quality:** AI agents inspect datasets, profile columns, detect anomalies, and identify data-quality issues.
- **Human-in-the-Loop:** Remediation proposals require human approval before execution.
- **Automated Data Ingestion:** Supports CSV files, APIs, and database ingestion.
- **Intelligent Remediation:** Generates remediation plans for missing values, invalid records, and schema-related issues.
- **SQL Safety Validation:** Restricts generated SQL to approved operations and tables.
- **Atomic Execution:** Applies transformations within transactions, verifies results, and rolls back failed executions.
- **Anomaly Detection:** Identifies suspicious values without automatically deleting potentially legitimate records.
- **Pipeline Monitoring:** Classifies failures, handles recoverable errors, and escalates risky failures.
- **Workflow Orchestration:** Uses Apache Airflow to schedule and coordinate pipeline execution.
- **Analytics Engineering:** Uses dbt to build staging models and analytical marts.
- **Local LLM Integration:** Supports Ollama for local inference without requiring paid LLM APIs.
- **Multiple Interfaces:** Provides a FastAPI service, Streamlit dashboard, and command-line interface.

## Technology Stack

| Category | Technologies |
|---|---|
| Language | Python |
| AI Agents | LangGraph, Ollama |
| Data Processing | Pandas |
| API | FastAPI |
| Dashboard | Streamlit |
| Orchestration | Apache Airflow |
| Analytics Engineering | dbt |
| Analytics | DuckDB |
| Database | SQLite, PostgreSQL |
| Object Storage | MinIO |
| Containerization | Docker, Docker Compose |
| Testing | Pytest |

## Quick Start

### Option A: Run Locally (SQLite)

The simplest way to explore the platform without Docker.

**1. Clone the repository**

```bash
git clone https://github.com/GZ30eee/agentic-data-engineering-platform.git
cd agentic-data-engineering-platform
```

**2. Create a virtual environment**

```bash
python -m venv .venv
```

Activate it on Windows:

```powershell
.venv\Scripts\Activate.ps1
```

**3. Install dependencies**

```bash
pip install -r requirements-dev.txt
```

**4. Run tests**

```bash
make test
```

**5. Run the demo**

```bash
make demo
```

This generates sample sales data, performs agent analysis, creates a remediation proposal, executes the approved changes, and generates a report.

**6. Start the API**

```bash
make api
```

API documentation: http://localhost:8000/docs

**7. Start the dashboard**

Open another terminal:

```bash
make dashboard
```

Dashboard: http://localhost:8501

### Option B: Run the Full Stack

Run the complete infrastructure using Docker Compose.

**1. Configure environment variables**

```bash
cp .env.example .env
```

**2. Start the services**

```bash
docker compose up -d --build
```

**3. Download the local LLM**

```bash
docker compose exec ollama ollama pull llama3.2:3b
```

This is a one-time download of approximately 2 GB.

**4. Access the services**

| Service | URL | Default Credentials |
|---|---|---|
| Streamlit Dashboard | http://localhost:8501 | — |
| FastAPI Documentation | http://localhost:8000/docs | — |
| Airflow | http://localhost:8080 | admin / admin |
| MinIO Console | http://localhost:9001 | minioadmin / minioadmin |

**5. Run the pipeline**

Place a sales CSV file inside:

```text
data/incoming/
```

Airflow schedules the pipeline every five minutes. You can also trigger the `sales_pipeline` DAG manually.

The agent analyzes the incoming data and creates a remediation proposal. Review and approve it through the dashboard.

If Ollama is unavailable or disabled, the platform falls back to its rule-based planner.

## How the AI Agents Work

The platform uses specialized agents and tools to separate analysis, decision-making, execution, and monitoring.

| Component | Responsibility |
|---|---|
| Data Quality Agent | Profiles datasets and identifies quality issues |
| SQL Generator Agent | Produces remediation plans and uses vetted SQL templates |
| Pipeline Monitor Agent | Classifies failures and coordinates recovery |
| LangGraph Workflow | Coordinates agent execution and workflow state |
| LLM Integration | Uses Ollama for local reasoning |

### Agent Workflow

1. **Inspect:** Read the incoming dataset and identify its structure.
2. **Profile:** Analyze columns, data types, missing values, and distributions.
3. **Detect:** Identify anomalies and data-quality violations.
4. **Plan:** Propose remediation strategies.
5. **Generate:** Render SQL from predefined, vetted templates.
6. **Validate:** Check SQL against the safety rules.
7. **Approve:** Persist the proposal and wait for human authorization.
8. **Execute:** Apply approved transformations.
9. **Verify:** Validate the resulting dataset.
10. **Report:** Generate an execution summary.

## Engineering Decisions & Safety

### 1. The LLM Does Not Write SQL

The LLM is responsible for reasoning about ambiguous remediation decisions, such as whether missing prices should be imputed or quarantined.

SQL generation is handled by deterministic code and predefined templates.

This separation prevents untrusted LLM output from directly controlling database execution.

### 2. SQL Safety Validator

Implemented in `transformations/validate_data.py`.

The validator enforces restrictions including:

- Only approved INSERT, UPDATE, and DELETE operations.
- Operations restricted to three permitted tables.
- No DDL statements.
- No stacked SQL statements.
- No SQL comments.
- Scoped DELETE operations.
- SQL is validated again immediately before execution.

The `raw_sales` table remains immutable.

### 3. Human-in-the-Loop Execution

The analysis workflow and execution workflow are separate.

The analysis graph creates and persists a remediation proposal. The execution graph only proceeds after approval.

An optional configuration:

```env
AUTO_APPROVE_LOW_RISK=true
```

Allows unattended execution for changes affecting no more than the configured low-risk percentage.

### 4. Atomic and Idempotent Processing

- Reprocessing a file replaces its previous output.
- Transformations run inside a database transaction.
- Verification occurs before the transaction commits.
- Failed verification triggers rollback.

### 5. Intelligent Failure Recovery

The Pipeline Monitor Agent classifies failures such as:

- Encoding issues.
- Malformed CSV files.
- Schema changes.
- Transient database failures.

It can retry recoverable failures, request human intervention for risky cases, and escalate after `MAX_RETRY_ATTEMPTS`.

### 6. Anomalies Are Flagged, Not Automatically Deleted

Unusual values are not necessarily invalid.

For example, an unusually large sales transaction could represent a legitimate business event.

The platform flags anomalies for review rather than automatically removing them.

## Project Structure

```text
agentic-data-engineering-platform/
│
├── agents/                  # LangGraph agents and AI tools
│   ├── graph.py
│   ├── tools.py
│   ├── data_quality_agent.py
│   ├── sql_generator_agent.py
│   ├── pipeline_monitor_agent.py
│   └── llm.py
│
├── airflow/
│   └── dags/                # Airflow DAG definitions
│
├── analytics/               # DuckDB analytics
├── api/                     # FastAPI application
├── core/                    # Configuration and utilities
├── dashboard/               # Streamlit dashboard
├── data/                    # Data lifecycle directories
├── docker/                  # Infrastructure configuration
├── ingestion/               # CSV, API, database ingestion
├── pipeline/                # Pipeline orchestration
├── quality/                 # Profiling and anomaly detection
├── scripts/                 # Demo and sample data generation
├── storage/                 # Local storage and MinIO
├── tests/                   # Automated test suite
│
├── transformations/
│   ├── clean_data.py
│   ├── sql_templates.py
│   ├── validate_data.py
│   └── dbt_project/
│       └── models/
│           ├── staging/
│           └── marts/
│
├── warehouse/               # Database schema and repository
│
├── cli.py
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## Configuration

The platform can be configured through environment variables in `.env`.

| Variable | Description |
|---|---|
| `DATABASE_URL` | Database connection (SQLite by default) |
| `OLLAMA_URL` | Ollama service endpoint |
| `OLLAMA_MODEL` | Local LLM model |
| `LLM_ENABLED` | Enable or disable LLM inference |
| `AUTO_APPROVE_LOW_RISK` | Enable automatic approval for low-risk changes |
| `LOW_RISK_THRESHOLD_PCT` | Maximum percentage of affected rows for low-risk approval |
| `DATE_DAYFIRST` | Configure date parsing convention |
| `MINIO_*` | MinIO connection and storage configuration |
| `NOTIFY_WEBHOOK_URL` | Optional notification webhook |

Refer to `.env.example` for the complete configuration.

## Testing

The project includes an automated Pytest suite covering:

- API functionality.
- Data cleaning and transformation.
- LLM planner behavior.
- Pipeline monitoring.
- End-to-end pipeline execution.
- SQL safety validation.

Run the complete test suite:

```bash
make test
```

The current test suite contains 32 tests.

## Current Limitations & Future Improvements

| Current Limitation | Planned Improvement |
|---|---|
| Processes one file at a time | Parallel processing and concurrent pipelines |
| Deduplication is limited to individual files | Cross-file deduplication |
| Custom Pandas data-quality checks | Optional Great Expectations integration |
| Basic API security | Authentication and role-based access control |
| Basic database schema management | Alembic migrations |
| Local orchestration setup | CeleryExecutor or KubernetesExecutor for larger deployments |

## Design Philosophy

The platform follows a few important engineering principles:

- **Safety over autonomy:** AI proposes changes; controlled execution applies them.
- **Deterministic execution:** Critical data transformations are handled by validated code.
- **Human oversight:** Risky data changes require explicit approval.
- **Reproducibility:** Processing is designed to be repeatable and idempotent.
- **Observability:** Pipeline failures and execution results are reported.
- **Open source:** Built with free and open-source technologies.

---

## License

Add a LICENSE file before publishing if you intend to grant others permission to use, modify, and distribute the project. An open-source license such as MIT is one option.

## Author

**GZ30eee**

GitHub: https://github.com/GZ30eee

---
