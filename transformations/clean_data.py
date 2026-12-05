"""Deterministic standardisation (no judgement calls): trim text, parse messy dates and
numbers into typed values. Unparseable values become NULL and are handled by the
agent-approved SQL steps afterwards."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pandas as pd

BASE_DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%d.%m.%Y"]
ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MIN_DATE = date(2000, 1, 1)


def date_formats(dayfirst: bool) -> list[str]:
    return BASE_DATE_FORMATS + (["%d/%m/%Y", "%d-%m-%Y"] if dayfirst else ["%m/%d/%Y", "%m-%d-%Y"])


def parse_date_value(value, formats: list[str]) -> str | None:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    s = str(value).strip()
    for fmt in formats:
        try:
            d = datetime.strptime(s, fmt).date()
        except ValueError:
            continue
        if MIN_DATE <= d <= date.today() + timedelta(days=1):   # reject absurd/future dates
            return d.isoformat()
        return None
    return None


def parse_dates(series: pd.Series, dayfirst: bool = True) -> pd.Series:
    fmts = date_formats(dayfirst)
    return series.astype("object").map(lambda v: parse_date_value(v, fmts))


def parse_number(value) -> float:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return float("nan")
    cleaned = re.sub(r"[^\d.\-]", "", str(value))      # drops $ ₹ , spaces text
    try:
        return float(cleaned)
    except ValueError:
        return float("nan")


def parse_numbers(series: pd.Series) -> pd.Series:
    return series.astype("object").map(parse_number).astype("float64")


def _text(series: pd.Series, title: bool = False) -> pd.Series:
    def f(v):
        if v is None or (not isinstance(v, str) and pd.isna(v)):
            return None
        s = str(v).strip()
        if not s:
            return None
        return s.title() if title else s
    return series.astype("object").map(f)


def standardize(raw: pd.DataFrame, dayfirst: bool = True) -> pd.DataFrame:
    """raw (text) -> typed dataframe matching stg_sales."""
    out = pd.DataFrame(index=raw.index)
    out["transaction_id"] = _text(raw["transaction_id"])
    out["customer_id"] = _text(raw["customer_id"])
    out["product_id"] = _text(raw["product_id"])
    out["product_name"] = _text(raw["product_name"])
    out["country"] = _text(raw["country"], title=True) if "country" in raw else None
    out["quantity"] = parse_numbers(raw["quantity"])
    out["unit_price"] = parse_numbers(raw["unit_price"])
    out["transaction_date"] = parse_dates(raw["transaction_date"], dayfirst)
    if "_source_file" in raw:
        out["_source_file"] = raw["_source_file"]
    if "_row_id" in raw:
        out["_row_id"] = raw["_row_id"].astype(int)
    return out
