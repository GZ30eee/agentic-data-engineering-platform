"""Parameterised SQL templates for each remediation action.

The LLM never writes SQL. It chooses *which* of these vetted actions/strategies apply;
the SQL below is rendered deterministically and then checked by validate_sql()."""
from __future__ import annotations

COLS = ("transaction_id, customer_id, product_id, product_name, country, quantity, "
        "unit_price, transaction_date, _source_file, _row_id")

# Order matters: dedupe LAST so a valid copy survives when the first copy was invalid.
STEP_ORDER = ["missing_transaction_id", "missing_customer_id", "invalid_dates",
              "invalid_quantity", "invalid_price", "missing_price", "duplicate_transactions"]

CONDITIONS = {
    "missing_transaction_id": "transaction_id IS NULL",
    "missing_customer_id": "customer_id IS NULL",
    "invalid_dates": "transaction_date IS NULL",
    "invalid_quantity": "(quantity IS NULL OR quantity <= 0)",
    "invalid_price": "(unit_price IS NOT NULL AND unit_price <= 0)",
    "missing_price": "unit_price IS NULL",
    "duplicate_transactions":
        "_row_id NOT IN (SELECT MIN(_row_id) FROM stg_sales GROUP BY transaction_id)",
}

DESCRIPTIONS = {
    "missing_transaction_id": "Quarantine rows without a transaction_id",
    "missing_customer_id": "Quarantine rows without a customer_id",
    "invalid_dates": "Quarantine rows whose date is missing, unparseable or out of range",
    "invalid_quantity": "Quarantine rows with a missing, zero or negative quantity",
    "invalid_price": "Quarantine rows with a zero or negative unit price",
    "missing_price": "Handle missing unit prices (strategy chosen by the agent)",
    "duplicate_transactions": "Keep the first row per transaction_id, quarantine the duplicates",
}

# :price_cap is computed deterministically at execution time (upper IQR fence of valid prices) so
# extreme outliers do not distort the product average used for imputation.
IMPUTE_SQL = ("UPDATE stg_sales SET unit_price = (SELECT AVG(s2.unit_price) FROM stg_sales s2 "
              "WHERE s2.product_id = stg_sales.product_id AND s2.unit_price IS NOT NULL "
              "AND s2.unit_price > 0 AND s2.unit_price <= :price_cap) "
              "WHERE unit_price IS NULL")


def _quarantine(cond: str, reason: str) -> list[str]:
    return [
        f"INSERT INTO quarantine_sales ({COLS}, reason) SELECT {COLS}, '{reason}' FROM stg_sales WHERE {cond}",
        f"DELETE FROM stg_sales WHERE {cond}",
    ]


def build_steps(plan: dict) -> list[dict]:
    actions = set(plan.get("actions", []))
    strategy = plan.get("price_strategy", "quarantine")
    steps: list[dict] = [{
        "name": "prepare",
        "description": "Make the load idempotent: remove earlier output for this source file",
        "statements": [
            "DELETE FROM clean_sales WHERE _source_file = :source_file",
            "DELETE FROM quarantine_sales WHERE _source_file = :source_file",
        ],
    }]
    for key in STEP_ORDER:
        if key not in actions:
            continue
        stmts: list[str] = []
        desc = DESCRIPTIONS[key]
        if key == "missing_price" and strategy == "impute":
            desc = ("Impute missing unit prices with the average price of the same product; "
                    "quarantine rows that still have no price")
            stmts.append(IMPUTE_SQL)
        stmts += _quarantine(CONDITIONS[key], key)
        steps.append({"name": key, "description": desc, "statements": stmts})
    steps.append({
        "name": "load_clean",
        "description": "Load the surviving rows into clean_sales (adds total_amount)",
        "statements": [
            "INSERT INTO clean_sales (transaction_id, customer_id, product_id, product_name, country, "
            "quantity, unit_price, total_amount, transaction_date, _source_file) "
            "SELECT transaction_id, customer_id, product_id, product_name, country, quantity, "
            "unit_price, quantity * unit_price, transaction_date, _source_file FROM stg_sales"
        ],
    })
    return steps
