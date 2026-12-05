from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("agentic_de")
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    logger.addHandler(h)
    logger.setLevel(logging.INFO)


def log_event(run_id: str | None, node: str, message: str, detail: Any = None, level: str = "info") -> None:
    """Write to the python log AND to the agent_events table (shown in the dashboard)."""
    getattr(logger, "warning" if level == "warning" else "error" if level == "error" else "info")(
        "[%s] %s: %s", (run_id or "-")[:8], node, message)
    try:
        from warehouse import repo
        repo.add_event(run_id, node, message, detail, level)
    except Exception as exc:  # logging must never break the pipeline
        logger.error("could not persist event: %s", exc)
