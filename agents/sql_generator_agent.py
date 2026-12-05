"""SQL Generator Agent: plan -> concrete SQL steps -> safety validation."""
from __future__ import annotations

from transformations.sql_templates import build_steps
from transformations.validate_data import ValidationResult, validate_sql


def generate_sql(plan: dict) -> list[dict]:
    return build_steps(plan)


def propose_sql(plan: dict) -> tuple[list[dict], ValidationResult]:
    steps = generate_sql(plan)
    return steps, validate_sql(steps)
