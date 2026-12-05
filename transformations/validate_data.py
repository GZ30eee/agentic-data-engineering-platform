"""Safety gate for agent-proposed SQL (validate_sql) and post-load verification (verify_output)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy import text

from core.config import get_settings
from quality.profiling import profile_dataframe

WRITE_TABLES = {"stg_sales", "quarantine_sales", "clean_sales"}
READ_TABLES = WRITE_TABLES
FORBIDDEN = re.compile(
    r"\b(DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|ATTACH|DETACH|COPY|PRAGMA|VACUUM|EXEC|EXECUTE|CALL|"
    r"MERGE|REPLACE|RETURNING|INTO\s+OUTFILE|LOAD_EXTENSION|pg_\w+|information_schema|sqlite_\w+)\b",
    re.IGNORECASE)
TABLE_REF = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([A-Za-z_][\w.]*)", re.IGNORECASE)


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)


def validate_statement(stmt: str) -> list[str]:
    errors: list[str] = []
    s = stmt.strip().rstrip(";").strip()
    if not s:
        return ["empty statement"]
    if ";" in s:
        errors.append("multiple statements are not allowed")
    if "--" in s or "/*" in s:
        errors.append("SQL comments are not allowed")
    if FORBIDDEN.search(s):
        errors.append(f"forbidden keyword: {FORBIDDEN.search(s).group(0)}")
    verb = s.split(None, 1)[0].upper()
    if verb not in {"INSERT", "DELETE", "UPDATE"}:
        errors.append(f"only INSERT/DELETE/UPDATE are allowed, got {verb}")
        return errors
    tables = [t.lower() for t in TABLE_REF.findall(s)]
    for t in tables:
        if t not in READ_TABLES:
            errors.append(f"table not allowed: {t}")
    m = re.match(r"(?i)^(INSERT\s+INTO|DELETE\s+FROM|UPDATE)\s+([A-Za-z_]\w*)", s)
    if not m:
        errors.append("could not parse target table")
        return errors
    target = m.group(2).lower()
    if target not in WRITE_TABLES:
        errors.append(f"cannot write to {target}")
    if verb in {"DELETE", "UPDATE"} and not re.search(r"\bWHERE\b", s, re.IGNORECASE):
        errors.append(f"{verb} without WHERE is not allowed")
    if verb == "DELETE" and target in {"clean_sales", "quarantine_sales"} \
            and ":source_file" not in s:
        errors.append(f"DELETE on {target} must be scoped by _source_file = :source_file")
    if verb == "UPDATE" and target != "stg_sales":
        errors.append("UPDATE is only allowed on the stg_sales working table")
    return errors


def validate_sql(steps: list[dict]) -> ValidationResult:
    errors: list[str] = []
    for step in steps:
        for stmt in step.get("statements", []):
            for e in validate_statement(stmt):
                errors.append(f"[{step.get('name')}] {e}: {stmt[:90]}")
    if not steps:
        errors.append("no steps proposed")
    return ValidationResult(ok=not errors, errors=errors)


def clean_to_raw(clean: pd.DataFrame) -> pd.DataFrame:
    """Render typed clean rows back to text so the same profiler can grade them."""
    raw = clean.copy().astype("object")
    for c in raw.columns:
        raw[c] = raw[c].map(lambda v: None if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v))
    return raw


def verify_output(conn, source_file: str, rows_in: int) -> dict:
    """Independent checks on what was actually loaded. Works on any open connection, so it can
    run inside the load transaction (and roll it back on failure)."""
    clean = pd.read_sql(text("SELECT * FROM clean_sales WHERE _source_file = :f"), conn,
                        params={"f": source_file})
    quarantined = conn.execute(text("SELECT COUNT(*) FROM quarantine_sales WHERE _source_file = :f"),
                               {"f": source_file}).scalar() or 0
    prof = profile_dataframe(clean_to_raw(clean[[c for c in clean.columns if not c.startswith("_")
                                                 and c != "total_amount"]]),
                             dayfirst=get_settings().dayfirst)
    total_ok = bool(((clean["quantity"] * clean["unit_price"] - clean["total_amount"]).abs() < 1e-6).all()) \
        if len(clean) else True
    checks = [
        {"name": "row_reconciliation", "passed": len(clean) + int(quarantined) == rows_in,
         "detail": f"{len(clean)} clean + {int(quarantined)} quarantined vs {rows_in} rows in"},
        {"name": "no_remaining_quality_issues", "passed": prof["rows_with_issues"] == 0,
         "detail": f"issues found in clean data: {prof['issue_counts']}"},
        {"name": "unique_transaction_ids", "passed": bool(clean["transaction_id"].is_unique),
         "detail": "transaction_id is unique within the loaded file"},
        {"name": "total_amount_consistent", "passed": total_ok,
         "detail": "total_amount == quantity * unit_price"},
    ]
    return {"ok": all(c["passed"] for c in checks), "checks": checks,
            "clean_rows": int(len(clean)), "quarantined_rows": int(quarantined),
            "score_after": prof["quality_score"]}
