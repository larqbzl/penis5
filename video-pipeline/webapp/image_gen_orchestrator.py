#!/usr/bin/env python3
"""Background job controller for stage 7 (Atlas Cloud image generation).

Mirrors webapp/orchestrator.py's pattern (does not reimplement generation
logic — imports stage_7_generate_images.run_generation) but adds job
control that a single blocking `run()` call doesn't need for the full
11-stage pipeline: live progress via the manifest, and a stop button that
takes effect between dispatches (in-flight requests finish normally, no
new ones are started).

Usage (all output is a single JSON object on stdout):
    python webapp/image_gen_orchestrator.py --start --prompts-file input/image_prompts.txt
    python webapp/image_gen_orchestrator.py --status
    python webapp/image_gen_orchestrator.py --stop
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib import image_manifest as manifest_lib  # noqa: E402
from stages import stage_7_generate_images  # noqa: E402
from stages.utils import get_path, load_config  # noqa: E402

WEBAPP_DIR = Path(__file__).resolve().parent
STATUS_DIR = WEBAPP_DIR / "status"
JOB_STATUS_PATH = STATUS_DIR / "stage_7_images.json"
LOCK_PATH = STATUS_DIR / "stage_7_images.lock"
STOP_FLAG_PATH = STATUS_DIR / "stage_7_images_stop.flag"
MASTER_PROMPT_PATH = WEBAPP_DIR / "master_prompt.txt"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _lock_holder_alive() -> bool:
    if not LOCK_PATH.exists():
        return False
    try:
        data = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        return _pid_alive(int(data.get("pid", -1)))
    except Exception:
        return False


def _write_job_status(running: bool, summary: dict[str, Any] | None = None, error: str | None = None) -> None:
    _atomic_write_json(
        JOB_STATUS_PATH,
        {
            "running": running,
            "summary": summary,
            "error": error,
            "updated_at": time.time(),
        },
    )


def cmd_start(prompts_file: str | None) -> dict[str, Any]:
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    if _lock_holder_alive():
        return {"ok": False, "error": "Генерация уже запущена"}

    if STOP_FLAG_PATH.exists():
        STOP_FLAG_PATH.unlink()

    _atomic_write_json(LOCK_PATH, {"pid": os.getpid(), "started_at": time.time()})
    cfg = load_config()
    out_dir = get_path(cfg, "stage_7_dir")

    # Load master prompt from file (written by the webapp's master-prompt save).
    # Passed explicitly so the log can show whether it's active.
    master_prompt: str | None = None
    if MASTER_PROMPT_PATH.exists():
        _mp = MASTER_PROMPT_PATH.read_text(encoding="utf-8").strip()
        master_prompt = _mp if _mp else None

    def on_update(entries: list[dict[str, Any]]) -> None:
        _write_job_status(True, manifest_lib.summarize(entries))

    _write_job_status(True, None)
    try:
        prompts_path = Path(prompts_file) if prompts_file else None
        summary = stage_7_generate_images.run_generation(
            cfg,
            prompts_path=prompts_path,
            stop_flag_path=STOP_FLAG_PATH,
            on_update=on_update,
            master_prompt=master_prompt,
        )
        _write_job_status(False, summary)
        return {"ok": True, "summary": summary}
    except Exception as exc:
        _write_job_status(False, None, error=str(exc))
        return {"ok": False, "error": str(exc)}
    finally:
        if LOCK_PATH.exists():
            LOCK_PATH.unlink()
        if STOP_FLAG_PATH.exists():
            STOP_FLAG_PATH.unlink()
        _ = out_dir  # kept for readability/symmetry with other stages


def cmd_status() -> dict[str, Any]:
    cfg = load_config()
    out_dir = get_path(cfg, "stage_7_dir")
    entries = manifest_lib.load_manifest(out_dir)
    job = json.loads(JOB_STATUS_PATH.read_text(encoding="utf-8")) if JOB_STATUS_PATH.exists() else {"running": False}
    running = bool(job.get("running")) and _lock_holder_alive()
    return {
        "running": running,
        "summary": manifest_lib.summarize(entries) if entries else job.get("summary"),
        "entries": entries,
        "error": job.get("error"),
    }


def cmd_stop() -> dict[str, Any]:
    if not _lock_holder_alive():
        return {"ok": False, "error": "Генерация не запущена"}
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    STOP_FLAG_PATH.touch()
    return {"ok": True, "message": "Остановка запрошена — текущие запросы завершатся, новые не запускаются"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage 7 (Atlas Cloud) image-generation job controller")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--prompts-file", default=None)
    args = parser.parse_args()

    if args.start:
        print(json.dumps(cmd_start(args.prompts_file), ensure_ascii=False))
        return 0
    if args.status:
        print(json.dumps(cmd_status(), ensure_ascii=False))
        return 0
    if args.stop:
        print(json.dumps(cmd_stop(), ensure_ascii=False))
        return 0

    parser.error("one of --start, --status, --stop is required")
    return 2


# ---------------------------------------------------------------------------
# NOTE: retry logic is handled entirely in the Express API server
# (routes/image-gen.ts → POST /api/image-gen/retry/:index) which resets the
# manifest entry to "pending" and spawns this orchestrator with --start.
# The orchestrator's existing resumability logic then runs only the reset
# entry (all others stay "completed") — no separate --retry command needed.
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    raise SystemExit(main())
