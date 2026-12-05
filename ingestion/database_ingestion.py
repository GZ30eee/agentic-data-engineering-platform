"""Database ingestion: extract from a source database (e.g. an OLTP PostgreSQL) into a CSV
in data/incoming."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from core.config import ensure_dirs


def extract_query_to_csv(source_url: str, query: str, dest_name: str) -> Path:
    engine = create_engine(source_url)
    with engine.connect() as conn:
        df = pd.read_sql(text(query), conn)
    dest = ensure_dirs().incoming_dir / dest_name
    df.to_csv(dest, index=False)
    return dest
