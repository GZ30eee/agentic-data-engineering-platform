"""Data profiling: counts every class of problem and computes a 0-100 quality score.

The issue keys are shared with the planner / SQL templates so a detected problem maps
one-to-one onto a remediation step."""
from __future__ import annotations

import re
from functools import reduce

import pandas as pd

from transformations.clean_data import ISO_RE, standardize

ISSUE_KEYS = ["missing_transaction_id", "missing_customer_id", "invalid_dates",
              "invalid_quantity", "invalid_price", "missing_price", "duplicate_transactions"]

BUSINESS_COLS = ["transaction_id", "customer_id", "product_id", "product_name",
                 "quantity", "unit_price", "transaction_date", "country"]


def records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> JSON-safe list of dicts (NaN -> None)."""
    return [{k: (None if (v is None or (not isinstance(v, str) and pd.isna(v))) else v)
             for k, v in row.items()} for row in df.to_dict("records")]


def profile_dataframe(raw: pd.DataFrame, dayfirst: bool = True, sample_size: int = 3) -> dict:
    n = len(raw)
    present = [c for c in BUSINESS_COLS if c in raw.columns]
    std = standardize(raw, dayfirst)

    tid, price, qty = std["transaction_id"], std["unit_price"], std["quantity"]
    masks = {
        "missing_transaction_id": tid.isna(),
        "missing_customer_id": std["customer_id"].isna(),
        "invalid_dates": std["transaction_date"].isna(),
        "invalid_quantity": qty.isna() | (qty <= 0),
        "invalid_price": price.notna() & (price <= 0),
        "missing_price": price.isna(),
        "duplicate_transactions": tid.notna() & tid.duplicated(keep="first"),
    }
    masks = {k: v.fillna(False).astype(bool) for k, v in masks.items()}
    any_issue = reduce(lambda a, b: a | b, masks.values()) if n else pd.Series([], dtype=bool)
    rows_with_issues = int(any_issue.sum()) if n else 0

    raw_date = raw["transaction_date"] if "transaction_date" in raw else pd.Series([None] * n)
    date_missing = raw_date.isna()
    date_unparseable = raw_date.notna() & std["transaction_date"].isna()
    date_nonstandard = (raw_date.notna() & std["transaction_date"].notna()
                        & ~raw_date.astype("object").map(lambda v: bool(v) and bool(ISO_RE.fullmatch(str(v).strip()))))
    price_text = (raw["unit_price"].notna() & raw["unit_price"].astype("object")
                  .map(lambda v: bool(v) and bool(re.search(r"[^\d.\-]", str(v))))) if "unit_price" in raw else pd.Series([False] * n)

    dup_ids = (tid[masks["duplicate_transactions"]].value_counts().head(5).to_dict()
               if n else {})
    return {
        "rows": n,
        "columns": list(raw.columns),
        "null_counts": {c: int(raw[c].isna().sum()) for c in present},
        "issue_counts": {k: int(masks[k].sum()) for k in ISSUE_KEYS},
        "rows_with_issues": rows_with_issues,
        "quality_score": round(100.0 * (1 - rows_with_issues / n), 2) if n else 100.0,
        "fixed_automatically": {
            "non_iso_date_formats": int(date_nonstandard.sum()),
            "currency_symbols_in_price": int(price_text.sum()),
        },
        "date_breakdown": {"missing": int(date_missing.sum()),
                           "unparseable_or_out_of_range": int(date_unparseable.sum())},
        "duplicate_id_examples": {str(k): int(v) for k, v in dup_ids.items()},
        "samples": {k: records(raw.loc[masks[k], present].head(sample_size)) for k in ISSUE_KEYS
                    if masks[k].any()},
    }
