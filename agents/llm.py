"""Thin client for a local Ollama server. Every function degrades gracefully (returns None /
False) so the system keeps working - with rule-based decisions - when no LLM is available."""
from __future__ import annotations

import json

import requests

from core.config import get_settings
from core.events import logger


def is_available() -> bool:
    s = get_settings()
    if not s.llm_enabled:
        return False
    try:
        r = requests.get(f"{s.ollama_url}/api/tags", timeout=2)
        r.raise_for_status()
        names = [m.get("name", "") for m in r.json().get("models", [])]
        wanted = s.ollama_model
        ok = any(n == wanted or n.split(":")[0] == wanted.split(":")[0] and ":" not in wanted
                 for n in names)
        if not ok:
            logger.warning("Ollama is up but model %s is not pulled (have: %s)", wanted, names)
        return ok
    except Exception:
        return False


def _chat(system: str, user: str, as_json: bool) -> str | None:
    s = get_settings()
    body = {"model": s.ollama_model, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": 0.1}}
    if as_json:
        body["format"] = "json"
    try:
        r = requests.post(f"{s.ollama_url}/api/chat", json=body, timeout=s.llm_timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]
    except Exception as exc:
        logger.warning("LLM call failed: %s", exc)
        return None


def chat_json(system: str, user: str) -> dict | None:
    if not is_available():
        return None
    out = _chat(system, user, as_json=True)
    if not out:
        return None
    try:
        data = json.loads(out)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        logger.warning("LLM returned invalid JSON: %.200s", out)
        return None


def chat_text(system: str, user: str) -> str | None:
    if not is_available():
        return None
    out = _chat(system, user, as_json=False)
    return out.strip() if out else None
