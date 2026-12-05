"""REST API ingestion: pull JSON, flatten it and drop a CSV into data/incoming so the
normal pipeline (and the agent) picks it up like any other file."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import requests

from core.config import ensure_dirs


def fetch_api_to_csv(url: str, dest_name: str, records_key: str | None = None,
                     column_map: dict[str, str] | None = None, params: dict | None = None,
                     headers: dict | None = None, timeout: int = 30) -> Path:
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    records = payload[records_key] if records_key else payload
    df = pd.json_normalize(records)
    if column_map:
        df = df.rename(columns=column_map)
    dest = ensure_dirs().incoming_dir / dest_name
    df.to_csv(dest, index=False)
    return dest
