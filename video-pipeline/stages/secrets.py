"""Local secrets overlay for the video pipeline.

Priority order (highest → lowest):
  1. video-pipeline/.local_secrets.json  — written by the web UI Settings panel
  2. os.environ                          — Replit Secrets / shell environment

The JSON file is listed in .gitignore and never committed. It lets the web UI
save API keys at runtime without requiring manual access to Replit Secrets.

Usage in stage files:
    from stages.secrets import get_secret
    api_key = get_secret("VOICER_API_KEY")
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_SECRETS_FILE = Path(__file__).resolve().parent.parent / ".local_secrets.json"


def get_secret(key: str) -> str:
    """Return the secret value for *key*, or empty string if not set anywhere."""
    try:
        if _SECRETS_FILE.exists():
            data = json.loads(_SECRETS_FILE.read_text(encoding="utf-8"))
            val = (data.get(key) or "").strip()
            if val:
                return val
    except Exception:
        pass
    return (os.environ.get(key) or "").strip()


def is_set(key: str) -> bool:
    """Return True if *key* has a non-empty value in either source."""
    return bool(get_secret(key))


def all_keys_status(keys: list[str]) -> dict[str, bool]:
    """Return {key: is_set} for each key in the list."""
    return {k: is_set(k) for k in keys}
