"""Statistical anomaly detection (IQR fences). Anomalies are REPORTED, never auto-removed:
a very large order may be a legitimate bulk purchase, so that is a human judgement."""
from __future__ import annotations

import pandas as pd

from transformations.clean_data import standardize


def detect_anomalies(raw: pd.DataFrame, dayfirst: bool = True, iqr_factor: float = 3.0,
                     max_samples: int = 15) -> dict:
    std = standardize(raw, dayfirst)
    std["total_amount"] = std["quantity"] * std["unit_price"]
    counts: dict[str, int] = {}
    samples: list[dict] = []
    for col in ("quantity", "unit_price", "total_amount"):
        s = std[col]
        s = s[s.notna() & (s > 0)]
        if len(s) < 20:
            continue
        q1, q3 = s.quantile(0.25), s.quantile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            continue
        fence = float(q3 + iqr_factor * iqr)
        idx = s[s > fence].index
        counts[f"{col}_outliers"] = int(len(idx))
        for i in list(idx)[:max_samples]:
            samples.append({
                "row_id": int(std.at[i, "_row_id"]) if "_row_id" in std else int(i),
                "transaction_id": std.at[i, "transaction_id"],
                "column": col, "value": round(float(std.at[i, col]), 2),
                "upper_fence": round(fence, 2),
            })
    return {"counts": counts, "total_flagged": int(sum(counts.values())),
            "samples": samples[:max_samples]}
