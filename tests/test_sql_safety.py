import pytest

from transformations.sql_templates import build_steps
from transformations.validate_data import validate_sql, validate_statement


def plan(**kw):
    base = {"actions": ["missing_customer_id", "missing_price", "duplicate_transactions"],
            "price_strategy": "impute"}
    return {**base, **kw}


def test_generated_sql_is_valid():
    assert validate_sql(build_steps(plan())).ok
    assert validate_sql(build_steps(plan(price_strategy="quarantine"))).ok
    assert validate_sql(build_steps({"actions": []})).ok


@pytest.mark.parametrize("stmt", [
    "DROP TABLE clean_sales",
    "DELETE FROM clean_sales",                                   # no WHERE
    "DELETE FROM clean_sales WHERE 1=1",                         # not scoped by source file
    "UPDATE clean_sales SET unit_price = 0 WHERE 1=1",           # UPDATE only on staging
    "INSERT INTO users (a) SELECT a FROM stg_sales",             # unknown table
    "INSERT INTO clean_sales SELECT * FROM pg_user",             # system catalog
    "DELETE FROM stg_sales WHERE 1=1; DROP TABLE raw_sales",     # stacked
    "DELETE FROM stg_sales WHERE 1=1 -- comment",
    "SELECT * FROM stg_sales",                                   # reads only are not steps
    "DELETE FROM raw_sales WHERE _row_id > 0",                   # raw is immutable
    "TRUNCATE stg_sales",
])
def test_rejects_unsafe(stmt):
    assert validate_statement(stmt)


def test_accepts_scoped_delete():
    assert not validate_statement("DELETE FROM clean_sales WHERE _source_file = :source_file")
