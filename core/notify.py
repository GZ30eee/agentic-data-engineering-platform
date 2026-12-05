from __future__ import annotations

import requests

from core.config import get_settings
from core.events import log_event, logger


def notify(subject: str, body: str = "", run_id: str | None = None, level: str = "info") -> None:
    """Notify humans. Always logged; also POSTed to NOTIFY_WEBHOOK_URL if configured
    (works with Slack/Discord-compatible webhooks and ntfy.sh topics)."""
    log_event(run_id, "notify", subject, {"body": body}, level=level)
    url = get_settings().notify_webhook_url
    if not url:
        return
    try:
        requests.post(url, json={"text": f"*{subject}*\n{body}"}, timeout=5)
    except Exception as exc:
        logger.warning("webhook failed: %s", exc)
