"""File lifecycle + optional MinIO (S3-compatible) data lake.

Local folders are always used. If MINIO_ENDPOINT is set, files are mirrored to buckets
raw/ processed/ archive/ so the project demonstrates a real data-lake layout."""
from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from core.config import ensure_dirs, get_settings
from core.events import logger

BUCKETS = ("raw", "processed", "archive")


def _client():
    s = get_settings()
    if not s.minio_endpoint:
        return None
    from minio import Minio
    return Minio(s.minio_endpoint, access_key=s.minio_access_key,
                 secret_key=s.minio_secret_key, secure=s.minio_secure)


def upload(local: Path, bucket: str, key: str | None = None) -> bool:
    """Best-effort upload; never fails the pipeline."""
    try:
        client = _client()
        if client is None:
            return False
        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
        client.fput_object(bucket, key or Path(local).name, str(local))
        return True
    except Exception as exc:
        logger.warning("MinIO upload skipped (%s): %s", bucket, exc)
        return False


def archive_incoming(file_name: str) -> Path | None:
    s = ensure_dirs()
    src = s.incoming_dir / file_name
    if not src.exists():
        return None
    dest = s.archive_dir / file_name
    shutil.move(str(src), str(dest))
    upload(dest, "archive")
    return dest


def reject_incoming(file_name: str) -> Path | None:
    s = ensure_dirs()
    src = s.incoming_dir / file_name
    if not src.exists():
        return None
    dest = s.rejected_dir / file_name
    shutil.move(str(src), str(dest))
    return dest


def export_clean(file_name: str) -> Path:
    """Write the cleaned rows for a file to data/processed (and the 'processed' bucket)."""
    from warehouse.db import get_engine
    s = ensure_dirs()
    with get_engine().connect() as conn:
        df = pd.read_sql(text("SELECT * FROM clean_sales WHERE _source_file = :f"), conn,
                         params={"f": file_name})
    dest = s.processed_dir / f"clean_{Path(file_name).stem}.csv"
    df.drop(columns=[c for c in df.columns if c.startswith("_")]).to_csv(dest, index=False)
    upload(dest, "processed")
    return dest
