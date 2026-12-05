import pandas as pd

from quality.profiling import profile_dataframe
from transformations.clean_data import date_formats, parse_date_value, parse_number, standardize


def test_dates_multiple_formats():
    f = date_formats(True)
    assert parse_date_value("2026-01-05", f) == "2026-01-05"
    assert parse_date_value("05/01/2026", f) == "2026-01-05"       # day first
    assert parse_date_value("05 Jan 2026", f) == "2026-01-05"
    assert parse_date_value("32/13/2026", f) is None
    assert parse_date_value("1999-01-01", f) is None               # out of range
    assert parse_date_value("2999-01-01", f) is None
    assert parse_date_value("05/01/2026", date_formats(False)) == "2026-05-01"   # month first


def test_numbers():
    assert parse_number("$1,299.50") == 1299.5
    assert parse_number("-5") == -5
    assert pd.isna(parse_number("abc")) and pd.isna(parse_number(None))


def test_profile_counts(messy_csv):
    from ingestion.csv_ingestion import read_csv_strings
    raw = read_csv_strings(messy_csv)
    raw["_row_id"] = range(1, len(raw) + 1)
    raw["_source_file"] = "x"
    p = profile_dataframe(raw)
    ic = p["issue_counts"]
    assert p["rows"] == 10
    assert ic["missing_customer_id"] == 1 and ic["missing_transaction_id"] == 1
    assert ic["duplicate_transactions"] == 1 and ic["invalid_dates"] == 1
    assert ic["invalid_quantity"] == 1 and ic["invalid_price"] == 1 and ic["missing_price"] == 1
    assert p["fixed_automatically"]["non_iso_date_formats"] == 3     # 2x dd/mm + 1x "07 Jan"
    assert p["fixed_automatically"]["currency_symbols_in_price"] == 2
    assert 0 < p["quality_score"] < 100


def test_standardize_types(messy_csv):
    from ingestion.csv_ingestion import read_csv_strings
    s = standardize(read_csv_strings(messy_csv))
    assert s["unit_price"].dtype == "float64" and s.loc[2, "unit_price"] == 1200.5
    assert s.loc[0, "country"] == "India"
