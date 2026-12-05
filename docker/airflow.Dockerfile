FROM apache/airflow:2.10.5-python3.11
USER airflow
# Pipeline code needs SQLAlchemy 2.x -> isolate it from Airflow's own environment.
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /home/airflow/pipeline_venv \
 && /home/airflow/pipeline_venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
# dbt in its own venv for the same reason.
RUN python -m venv /home/airflow/dbt_venv \
 && /home/airflow/dbt_venv/bin/pip install --no-cache-dir dbt-postgres
