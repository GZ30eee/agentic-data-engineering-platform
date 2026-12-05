"""The agent's tool belt. Each tool is a plain, testable function with a narrow responsibility.
The agent can ONLY act on data through these functions - there is no free-form code execution."""
from __future__ import annotations

import pandas as pd
from sqlalchemy import text

from agents import llm
from agents.sql_generator_agent import generate_sql as _generate_sql
from core.config import get_settings
from core.util import utcnow
from quality import anomaly_detection
from quality.profiling import profile_dataframe, records
from transformations.clean_data import standardize
from transformations.validate_data import ValidationResult, validate_sql as _validate_sql
from transformations.validate_data import verify_output as _verify_output
from warehouse.db import get_engine, stg_sales


class UnsafeSQLError(Exception):
    pass


class VerificationError(Exception):
    pass


def price_cap(std: pd.DataFrame) -> float:
    """Upper IQR fence of valid prices; used to keep outliers out of imputation averages."""
    s = std["unit_price"].dropna()
    s = s[s > 0]
    if s.empty:
        return 0.0
    if len(s) < 20:
        return float(s.max())
    q1, q3 = s.quantile(0.25), s.quantile(0.75)
    return float(q3 + 3 * (q3 - q1)) if q3 > q1 else float(s.max())


def load_raw(source_file: str) -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text("SELECT * FROM raw_sales WHERE _source_file = :f ORDER BY _row_id"),
                           conn, params={"f": source_file})


# 1 ------------------------------------------------------------------------------------
def inspect_dataset(source_file: str) -> dict:
    """Read schema, columns and data types."""
    df = load_raw(source_file)
    business = [c for c in df.columns if not c.startswith("_")]
    return {"source_file": source_file, "rows": int(len(df)), "columns": business,
            "non_null_counts": {c: int(df[c].notna().sum()) for c in business},
            "sample": records(df[business].head(5))}


# 2 ------------------------------------------------------------------------------------
def profile_data(source_file: str) -> dict:
    """Calculate nulls, duplicates and per-issue statistics."""
    return profile_dataframe(load_raw(source_file), dayfirst=get_settings().dayfirst)


# 3 ------------------------------------------------------------------------------------
def detect_anomalies(source_file: str) -> dict:
    """Find unusual-but-valid records (statistical outliers)."""
    return anomaly_detection.detect_anomalies(load_raw(source_file), dayfirst=get_settings().dayfirst)


# 4 ------------------------------------------------------------------------------------
def generate_sql(plan: dict) -> list[dict]:
    """Propose transformation SQL for an approved-type plan."""
    return _generate_sql(plan)


# 5 ------------------------------------------------------------------------------------
def validate_sql(steps: list[dict]) -> ValidationResult:
    """Check proposed SQL against the safety rules."""
    return _validate_sql(steps)


# 6 ------------------------------------------------------------------------------------
def execute_pipeline(source_file: str, steps: list[dict], price_strategy: str = "quarantine") -> dict:
    """Run an approved transformation atomically: stage -> apply SQL -> verify -> commit.
    Any failure (including a failed verification) rolls everything back."""
    validation = _validate_sql(steps)          # re-validated at execution time, never trust storage
    if not validation.ok:
        raise UnsafeSQLError("; ".join(validation.errors))
    raw = load_raw(source_file)
    rows_in = int(len(raw))
    std = standardize(raw, get_settings().dayfirst)[[c.name for c in stg_sales.columns]]
    params = {"source_file": source_file, "price_cap": price_cap(std)}
    results: list[dict] = []
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM stg_sales"))
        std.to_sql("stg_sales", conn, if_exists="append", index=False, chunksize=1000)
        for step in steps:
            for stmt in step["statements"]:
                res = conn.execute(text(stmt), params)
                results.append({"step": step["name"], "verb": stmt.split(None, 1)[0].upper(),
                                "rowcount": res.rowcount})
        verification = _verify_output(conn, source_file, rows_in)
        if not verification["ok"]:
            failed = [c for c in verification["checks"] if not c["passed"]]
            raise VerificationError(f"verification failed, rolled back: {failed}")
        reasons = {r[0]: int(r[1]) for r in conn.execute(text(
            "SELECT reason, COUNT(*) FROM quarantine_sales WHERE _source_file = :f GROUP BY reason"),
            {"f": source_file}).all()}
        conn.execute(text("DELETE FROM stg_sales"))
    imputed = 0
    if price_strategy == "impute":
        upd = [r["rowcount"] for r in results if r["step"] == "missing_price" and r["verb"] == "UPDATE"]
        imputed = max(0, (upd[0] if upd else 0) - reasons.get("missing_price", 0))
    return {"rows_in": rows_in, "rows_clean": verification["clean_rows"],
            "rows_quarantined": verification["quarantined_rows"], "quarantine_reasons": reasons,
            "imputed_prices": imputed, "statement_results": results, "verification": verification}


# 7 ------------------------------------------------------------------------------------
def verify_output(source_file: str, rows_in: int) -> dict:
    """Independently re-check the committed output."""
    with get_engine().connect() as conn:
        return _verify_output(conn, source_file, rows_in)


# 8 ------------------------------------------------------------------------------------
def generate_report(run_id: str, source_file: str, profile: dict, anomalies: dict, plan: dict,
                    result: dict | None = None, status: str = "awaiting approval") -> str:
    """Explain what happened. The facts are templated; an LLM only adds a short narrative."""
    ic = profile["issue_counts"]
    L = [f"# Data quality report: `{source_file}`", "",
         f"*Run `{run_id[:8]}` - generated {utcnow():%Y-%m-%d %H:%M} UTC - status: **{status}***", "",
         "## Summary", "",
         f"- Rows scanned: **{profile['rows']:,}**",
         f"- Quality score before: **{profile['quality_score']}**"
         + (f" -> after: **{result['verification']['score_after']}**" if result else ""),
         f"- Rows with at least one problem: **{profile['rows_with_issues']:,}**"]
    if result:
        L += [f"- Loaded to `clean_sales`: **{result['rows_clean']:,}**",
              f"- Quarantined: **{result['rows_quarantined']:,}**"]
        if result["imputed_prices"]:
            L.append(f"- Prices imputed from product average: **{result['imputed_prices']:,}**")
    L += ["", "## Issues detected", "", "| Issue | Rows |", "|---|---|"]
    L += [f"| {k.replace('_', ' ')} | {v:,} |" for k, v in ic.items()]
    fx = profile["fixed_automatically"]
    L += ["", "Fixed automatically (no approval needed): "
          f"{fx['non_iso_date_formats']:,} non-ISO dates normalised, "
          f"{fx['currency_symbols_in_price']:,} prices had currency symbols/commas stripped."]
    if plan["actions"]:
        L += ["", "## Agent plan", "", f"Planner: `{plan['planner']}` - risk: **{plan['risk']}** "
              f"({plan['estimated_pct_affected']}% of rows)", "", plan["rationale"], ""]
        L += [f"{i}. {d}" for i, d in enumerate(plan["action_descriptions"], 1)]
    if result:
        L += ["", "## Verification", ""]
        L += [f"- {'PASS' if c['passed'] else 'FAIL'} - {c['name']}: {c['detail']}"
              for c in result["verification"]["checks"]]
        if result["quarantine_reasons"]:
            L += ["", "Quarantine breakdown: " + ", ".join(f"{k}={v}" for k, v in
                                                        result["quarantine_reasons"].items())]
    if anomalies.get("total_flagged"):
        L += ["", "## Anomalies (flagged for review, not removed)", ""]
        L += [f"- row {a['row_id']} ({a['transaction_id']}): {a['column']}={a['value']} "
              f"above fence {a['upper_fence']}" for a in anomalies["samples"][:8]]
    narrative = llm.chat_text(
        "You are a data engineer. Write a 2-3 sentence plain-English summary for a business reader. "
        "Use only the numbers given.",
        f"file={source_file} rows={profile['rows']} score={profile['quality_score']} issues={ic} "
        f"outcome={'loaded' if result else 'awaiting approval'}")
    if narrative:
        L += ["", "## Agent summary", "", narrative]
    return "\n".join(L) + "\n"


TOOLS = {f.__name__: f for f in (inspect_dataset, profile_data, detect_anomalies, generate_sql,
                                  validate_sql, execute_pipeline, verify_output, generate_report)}
