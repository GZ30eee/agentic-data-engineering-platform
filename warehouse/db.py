"""Warehouse schema (SQLAlchemy Core) - one definition that works on PostgreSQL and SQLite.

Layers
  raw_sales        exactly what arrived (all text) + lineage columns
  stg_sales        typed working table for the file currently being processed
  clean_sales      validated, deduplicated analytics-ready rows
  quarantine_sales rows removed by the pipeline, with the reason
  pipeline_runs / dq_reports / proposals / agent_events   operational metadata
"""
from __future__ import annotations

import threading

from sqlalchemy import (Column, DateTime, Float, Integer, MetaData, String, Table, Text,
                        create_engine, func)
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateIndex, CreateTable

from core.config import get_settings

metadata = MetaData()

BUSINESS_COLUMNS = ["transaction_id", "customer_id", "product_id", "product_name",
                    "quantity", "unit_price", "transaction_date", "country"]

raw_sales = Table(
    "raw_sales", metadata,
    *[Column(c, Text) for c in BUSINESS_COLUMNS],
    Column("_source_file", String(255), index=True),
    Column("_row_id", Integer),
    Column("_ingested_at", DateTime, server_default=func.now()),
)

stg_sales = Table(
    "stg_sales", metadata,
    Column("transaction_id", Text), Column("customer_id", Text),
    Column("product_id", Text), Column("product_name", Text), Column("country", Text),
    Column("quantity", Float), Column("unit_price", Float),
    Column("transaction_date", String(10)),
    Column("_source_file", String(255)), Column("_row_id", Integer),
)

clean_sales = Table(
    "clean_sales", metadata,
    Column("transaction_id", Text, nullable=False), Column("customer_id", Text, nullable=False),
    Column("product_id", Text), Column("product_name", Text), Column("country", Text),
    Column("quantity", Float, nullable=False), Column("unit_price", Float, nullable=False),
    Column("total_amount", Float, nullable=False),
    Column("transaction_date", String(10), nullable=False),
    Column("_source_file", String(255), index=True),
    Column("_loaded_at", DateTime, server_default=func.now()),
)

quarantine_sales = Table(
    "quarantine_sales", metadata,
    Column("transaction_id", Text), Column("customer_id", Text),
    Column("product_id", Text), Column("product_name", Text), Column("country", Text),
    Column("quantity", Float), Column("unit_price", Float),
    Column("transaction_date", String(10)),
    Column("_source_file", String(255), index=True), Column("_row_id", Integer),
    Column("reason", String(64)),
    Column("_quarantined_at", DateTime, server_default=func.now()),
)

pipeline_runs = Table(
    "pipeline_runs", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(36), unique=True, nullable=False),
    Column("file_name", String(255), index=True),
    Column("status", String(32)),
    Column("attempt", Integer, default=1),
    Column("started_at", DateTime), Column("finished_at", DateTime),
    Column("rows_in", Integer), Column("rows_clean", Integer), Column("rows_quarantined", Integer),
    Column("quality_before", Float), Column("quality_after", Float),
    Column("message", Text), Column("error", Text),
)

dq_reports = Table(
    "dq_reports", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(36), unique=True, nullable=False),
    Column("file_name", String(255)),
    Column("created_at", DateTime), Column("updated_at", DateTime),
    Column("score_before", Float), Column("score_after", Float),
    Column("profile_json", Text), Column("anomalies_json", Text),
    Column("plan_json", Text), Column("result_json", Text), Column("report_md", Text),
)

proposals = Table(
    "proposals", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(36), index=True),
    Column("file_name", String(255)),
    Column("kind", String(20)),            # transform | retry
    Column("status", String(20)),          # pending | approved | rejected | executed | failed
    Column("risk", String(10)),
    Column("created_at", DateTime), Column("decided_at", DateTime),
    Column("decided_by", String(100)), Column("decision_note", Text),
    Column("rationale", Text), Column("plan_json", Text), Column("sql_json", Text),
)

agent_events = Table(
    "agent_events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts", DateTime), Column("run_id", String(36), index=True),
    Column("node", String(64)), Column("level", String(10)),
    Column("message", Text), Column("detail_json", Text),
)

_engines: dict[str, Engine] = {}
_lock = threading.Lock()


def get_engine() -> Engine:
    url = get_settings().database_url
    with _lock:
        if url not in _engines:
            kwargs: dict = {"future": True, "pool_pre_ping": True}
            if url.startswith("sqlite"):
                kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
            _engines[url] = create_engine(url, **kwargs)
        return _engines[url]


def reset_engines() -> None:
    with _lock:
        for e in _engines.values():
            e.dispose()
        _engines.clear()


def init_db() -> None:
    from core.config import ensure_dirs
    ensure_dirs()
    metadata.create_all(get_engine())


def render_postgres_ddl() -> str:
    from sqlalchemy.dialects import postgresql
    d = postgresql.dialect()
    parts = []
    for t in metadata.sorted_tables:
        parts.append(str(CreateTable(t).compile(dialect=d)).strip() + ";")
        for ix in t.indexes:
            parts.append(str(CreateIndex(ix).compile(dialect=d)).strip() + ";")
    return "-- Generated from warehouse/db.py:  python -m warehouse.db > warehouse/schema.sql\n\n" + "\n\n".join(parts) + "\n"


if __name__ == "__main__":
    print(render_postgres_ddl())
