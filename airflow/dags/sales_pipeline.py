"""Airflow DAG: scheduled, predictable orchestration around the agentic layer.

Airflow owns *when* and *in what order*; the agent owns *decisions*. Tasks run in a dedicated
virtualenv (/home/airflow/pipeline_venv) because this project needs SQLAlchemy 2.x while Airflow
2.x pins 1.4. Approvals are asynchronous: the DAG creates proposals; a human approves them in the
dashboard; the next DAG run (or the approval itself) executes them.

   scan_and_ingest -> agent_analyze -> execute_approved -> monitor_failures -> dbt_run -> dbt_test
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from airflow.decorators import dag, task
from airflow.operators.bash import BashOperator
from airflow.operators.python import ShortCircuitOperator

PY = os.getenv("PIPELINE_PYTHON", "/home/airflow/pipeline_venv/bin/python")
PROJECT = os.getenv("PROJECT_DIR", "/opt/project")
DBT = os.getenv("DBT_BIN", "/home/airflow/dbt_venv/bin/dbt")


def _on_failure(context):
    ti = context["task_instance"]
    try:
        import subprocess
        subprocess.run([PY, "-c",
                        "import sys; sys.path.insert(0, %r); from core.notify import notify; "
                        "notify(%r, %r, level='error')" % (
                            PROJECT, f"Airflow task failed: {ti.dag_id}.{ti.task_id}",
                            f"run={context.get('run_id')} try={ti.try_number}")], check=False)
    except Exception:
        pass


@dag(
    dag_id="sales_pipeline",
    description="Detect -> ingest -> agent analysis -> approved execution -> dbt marts",
    schedule="*/5 * * * *",
    start_date=datetime(2024, 1, 1),
    catchup=False,
    max_active_runs=1,          # stg_sales is a single working table: one run at a time
    default_args={"retries": 2, "retry_delay": timedelta(seconds=30), "on_failure_callback": _on_failure},
    tags=["agentic", "sales"],
)
def sales_pipeline():
    @task.external_python(python=PY)
    def scan_and_ingest(project: str = PROJECT) -> list[str]:
        import sys
        sys.path.insert(0, project)
        from pipeline import orchestrator as o
        run_ids = []
        for path in o.scan_incoming():
            rid = o.ingest_file(path)
            if rid:
                run_ids.append(rid)
        return run_ids

    @task.external_python(python=PY)
    def agent_analyze(run_ids: list[str], project: str = PROJECT) -> list[dict]:
        import sys
        sys.path.insert(0, project)
        from pipeline import orchestrator as o
        return [o.analyze_run(r) for r in run_ids]

    @task.external_python(python=PY, trigger_rule="all_done")
    def execute_approved(project: str = PROJECT) -> list[dict]:
        import sys
        sys.path.insert(0, project)
        from pipeline import orchestrator as o
        return o.execute_approved()

    @task.external_python(python=PY, trigger_rule="all_done")
    def monitor_failures(project: str = PROJECT) -> int:
        import sys
        sys.path.insert(0, project)
        from pipeline import orchestrator as o
        return o.monitor_failed_runs()

    dbt_enabled = ShortCircuitOperator(
        task_id="dbt_enabled", python_callable=lambda: os.getenv("DBT_ENABLED", "false").lower() == "true",
        trigger_rule="all_done")
    dbt_cmd = f"cd {PROJECT}/transformations/dbt_project && {DBT}"
    dbt_run = BashOperator(task_id="dbt_run", bash_command=f"{dbt_cmd} run --profiles-dir .")
    dbt_test = BashOperator(task_id="dbt_test", bash_command=f"{dbt_cmd} test --profiles-dir .")

    ids = scan_and_ingest()
    analyzed = agent_analyze(ids)
    executed = execute_approved()
    monitored = monitor_failures()
    analyzed >> executed >> monitored >> dbt_enabled >> dbt_run >> dbt_test


sales_pipeline()
