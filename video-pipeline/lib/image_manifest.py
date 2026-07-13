"""Manifest for stage 7 (Atlas Cloud image generation) — the single source
of truth for per-prompt status, used for:
  - ordering output files by prompt index (not completion order)
  - resumability (skip already-completed prompts on re-run)
  - the web UI's progress table and live cost counter

Stored as JSON at stage_7_dir/manifest.json. Each entry:
    {
      "index": int,
      "prompt_text": str,
      "status": "pending" | "processing" | "completed" | "failed",
      "prediction_id": str | None,
      "output_url": str | None,
      "local_path": str | None,      # relative to stage_7_dir
      "attempts": int,
      "cost": float,                 # USD, 0 until completed
      "created_at": float | None,
      "completed_at": float | None,
      "error": str | None,
    }
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

_WRITE_LOCK = threading.Lock()


def manifest_path(stage_7_dir: Path) -> Path:
    return stage_7_dir / "manifest.json"


def load_manifest(stage_7_dir: Path) -> list[dict[str, Any]]:
    path = manifest_path(stage_7_dir)
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_manifest(stage_7_dir: Path, entries: list[dict[str, Any]]) -> None:
    """Atomic write (tmp + os.replace), thread-safe within this process."""
    path = manifest_path(stage_7_dir)
    with _WRITE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        ordered = sorted(entries, key=lambda e: e["index"])
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def build_initial_entries(
    prompts: list[dict[str, Any]], existing: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge a freshly-parsed prompt list with an existing manifest.

    Resumability rule: an existing entry is kept as-is (not reset) if its
    index AND prompt_text both match the new parse — i.e. this is genuinely
    the same batch resuming, not a new/edited prompt reusing an old index.
    Anything else starts fresh as "pending".
    """
    existing_by_index = {e["index"]: e for e in existing}
    merged: list[dict[str, Any]] = []
    for p in prompts:
        prev = existing_by_index.get(p["index"])
        if (
            prev is not None
            and prev.get("prompt_text") == p["prompt_text"]
            and prev.get("status") == "completed"
        ):
            merged.append(prev)
            continue
        merged.append(
            {
                "index": p["index"],
                "prompt_text": p["prompt_text"],
                "status": "pending",
                "prediction_id": None,
                "output_url": None,
                "local_path": None,
                "attempts": 0,
                "cost": 0.0,
                "created_at": None,
                "completed_at": None,
                "error": None,
            }
        )
    return merged


def summarize(entries: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(entries)
    completed = sum(1 for e in entries if e["status"] == "completed")
    failed = sum(1 for e in entries if e["status"] == "failed")
    processing = sum(1 for e in entries if e["status"] == "processing")
    pending = sum(1 for e in entries if e["status"] == "pending")
    total_cost = round(sum(float(e.get("cost") or 0.0) for e in entries), 6)
    return {
        "total": total,
        "completed": completed,
        "failed": failed,
        "processing": processing,
        "pending": pending,
        "total_cost_usd": total_cost,
    }
