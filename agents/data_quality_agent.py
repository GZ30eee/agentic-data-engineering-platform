"""Data Quality Agent: turns a profile into a remediation PLAN.

Decision split (this is the key design choice):
  * the LLM  - picks the strategy for genuinely ambiguous problems (impute vs quarantine
               missing prices), judges severity and writes the human-readable rationale;
  * the code - guarantees completeness (every detected problem gets a remediation step),
               renders the SQL from vetted templates, scores risk and decides whether a
               human must approve.
If no LLM is reachable, a rule-based planner makes the same decisions."""
from __future__ import annotations

import json

from agents import llm
from core.config import get_settings
from quality.profiling import ISSUE_KEYS
from transformations.sql_templates import DESCRIPTIONS, STEP_ORDER

SYSTEM_PROMPT = """You are a careful senior data engineer reviewing a sales data file before it is loaded into a warehouse.
You receive a data-quality profile. Decide how to treat rows with a missing unit_price.
Options: "impute" (fill with the average price of the same product) or "quarantine" (set the rows aside).
Prefer "impute" only when few rows are affected (under about 5 percent of rows); otherwise prefer "quarantine".
Reply with JSON only, using exactly these keys:
{"price_strategy": "impute" | "quarantine", "severity": "low" | "medium" | "high", "rationale": "<max 90 words, plain English, mention the key numbers>"}"""


def _profile_brief(profile: dict, anomalies: dict) -> str:
    return json.dumps({
        "rows": profile["rows"], "quality_score": profile["quality_score"],
        "issue_counts": profile["issue_counts"],
        "fixed_automatically": profile["fixed_automatically"],
        "duplicate_id_examples": profile["duplicate_id_examples"],
        "anomalies_flagged": anomalies.get("counts", {}),
    })


def rule_based_plan(profile: dict) -> dict:
    n = max(profile["rows"], 1)
    miss = profile["issue_counts"]["missing_price"]
    strategy = "impute" if miss and miss / n <= 0.05 else "quarantine"
    bits = [f"{v} rows with {k.replace('_', ' ')}" for k, v in profile["issue_counts"].items() if v]
    rationale = (f"Scanned {profile['rows']} rows (quality score {profile['quality_score']}). "
                 f"Found: {'; '.join(bits) if bits else 'no blocking problems'}. "
                 + (f"Missing prices are {miss / n:.1%} of rows, so they will be "
                    f"{'imputed from the product average' if strategy == 'impute' else 'quarantined'}."
                    if miss else ""))
    return {"price_strategy": strategy, "severity": "low", "rationale": rationale.strip()}


def llm_plan(profile: dict, anomalies: dict) -> dict | None:
    data = llm.chat_json(SYSTEM_PROMPT, _profile_brief(profile, anomalies))
    if not data:
        return None
    strategy = str(data.get("price_strategy", "")).lower()
    if strategy not in {"impute", "quarantine"}:
        return None
    return {"price_strategy": strategy,
            "severity": str(data.get("severity", "medium")).lower(),
            "rationale": str(data.get("rationale", ""))[:900]}


def build_plan(profile: dict, anomalies: dict) -> dict:
    s = get_settings()
    decision = llm_plan(profile, anomalies)
    planner = f"ollama:{s.ollama_model}" if decision else "rules"
    if decision is None:
        decision = rule_based_plan(profile)

    counts = profile["issue_counts"]
    # Guardrail: the plan always covers every detected problem, whatever the LLM said.
    actions = [k for k in STEP_ORDER if counts.get(k, 0) > 0]
    affected = profile["rows_with_issues"]
    pct = round(100.0 * affected / profile["rows"], 2) if profile["rows"] else 0.0
    risk = "low" if pct <= s.low_risk_threshold_pct else "high"
    if decision["severity"] == "high":
        risk = "high"
    requires_approval = bool(actions) and not (s.auto_approve_low_risk and risk == "low")

    return {
        "planner": planner,
        "actions": actions,
        "action_descriptions": [DESCRIPTIONS[a] for a in actions],
        "price_strategy": decision["price_strategy"],
        "rationale": decision["rationale"],
        "severity": decision["severity"],
        "estimated_rows_affected": affected,
        "estimated_pct_affected": pct,
        "risk": risk,
        "requires_approval": requires_approval,
        "issue_counts": {k: counts[k] for k in ISSUE_KEYS},
    }
