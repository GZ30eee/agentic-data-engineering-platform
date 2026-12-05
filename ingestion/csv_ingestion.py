"""CSV ingestion: read everything as text (never lose information), normalise headers,
convert null-ish tokens to NULL, and land the rows in raw_sales with lineage columns."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from sqlalchemy import text

from warehouse.db import BUSINESS_COLUMNS, get_engine

REQUIRED_COLUMNS = ["transaction_id", "customer_id", "product_id", "product_name",
                    "quantity", "unit_price", "transaction_date"]
NULL_TOKENS = {"", "null", "none", "nan", "n/a", "na", "-", "#n/a", "nil"}


class SchemaError(Exception):
    """The file does not have the columns this pipeline needs."""


class EmptyFileError(Exception):
    """The file has a header but no rows."""


def read_csv_strings(path: str | Path, encoding: str = "utf-8", on_bad_lines: str = "error") -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=encoding,
                     on_bad_lines=on_bad_lines)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise SchemaError(f"missing required columns: {missing}; found: {list(df.columns)}")
    if "country" not in df.columns:
        df["country"] = None
    df = df[BUSINESS_COLUMNS].astype("object")
    for c in df.columns:
        stripped = df[c].map(lambda v: v.strip() if isinstance(v, str) else v)
        is_null = stripped.map(lambda v: v is None or str(v).strip().lower() in NULL_TOKENS)
        df[c] = stripped.where(~is_null, None)
    if df.empty:
        raise EmptyFileError(f"{Path(path).name} contains no data rows")
    return df.reset_index(drop=True)


def load_raw(df: pd.DataFrame, source_file: str) -> int:
    """Idempotently load a dataframe into raw_sales for one source file."""
    out = df.copy()
    out["_source_file"] = source_file
    out["_row_id"] = range(1, len(out) + 1)
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM raw_sales WHERE _source_file = :f"), {"f": source_file})
        out.to_sql("raw_sales", conn, if_exists="append", index=False, chunksize=1000)
    return len(out)


def ingest_csv(path: str | Path, **read_options) -> int:
    path = Path(path)
    return load_raw(read_csv_strings(path, **read_options), path.name)
