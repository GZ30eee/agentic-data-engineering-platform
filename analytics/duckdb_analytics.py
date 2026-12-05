"""Fast analytical queries with DuckDB over the warehouse's clean_sales table.

DuckDB runs in-process: we pull the (already clean) rows once and let DuckDB's vectorised engine
do the aggregations. Works the same whether the warehouse is PostgreSQL or SQLite."""
from __future__ import annotations

import duckdb
import pandas as pd
from sqlalchemy import text

from warehouse.db import get_engine


def _load() -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text("SELECT transaction_id, customer_id, product_id, product_name, country, "
                                "quantity, unit_price, total_amount, transaction_date FROM clean_sales"), conn)


def summary() -> dict:
    df = _load()
    if df.empty:
        return {"kpis": {"orders": 0, "revenue": 0, "customers": 0, "avg_order_value": 0},
                "monthly_revenue": [], "top_products": [], "revenue_by_country": []}
    con = duckdb.connect()
    con.register("sales", df)
    q = lambda sql: con.execute(sql).df().to_dict("records")  # noqa: E731
    kpis = q("""SELECT COUNT(*) AS orders, ROUND(SUM(total_amount),2) AS revenue,
                       COUNT(DISTINCT customer_id) AS customers,
                       ROUND(AVG(total_amount),2) AS avg_order_value FROM sales""")[0]
    return {
        "kpis": kpis,
        "monthly_revenue": q("""SELECT substr(transaction_date,1,7) AS month,
                                       ROUND(SUM(total_amount),2) AS revenue, COUNT(*) AS orders
                                FROM sales GROUP BY 1 ORDER BY 1"""),
        "top_products": q("""SELECT product_name, SUM(quantity) AS units, ROUND(SUM(total_amount),2) AS revenue
                             FROM sales GROUP BY 1 ORDER BY revenue DESC LIMIT 10"""),
        "revenue_by_country": q("""SELECT COALESCE(country,'Unknown') AS country,
                                          ROUND(SUM(total_amount),2) AS revenue
                                   FROM sales GROUP BY 1 ORDER BY revenue DESC"""),
    }
