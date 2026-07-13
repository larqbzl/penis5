#!/usr/bin/env python3
"""Thin checkpoint/status orchestrator for the web UI.

This file does NOT reimplement any pipeline logic. It imports the exact same
stage functions and STAGES dict that `run.py --stage N` uses, and wraps them
with:
  - on-disk checkpoint detection (has stage N already produced valid output?)
  - a status JSON file per stage, written before/after each stage run so a
    web frontend can poll progress without guessing from raw output files
  - a lock file so two pipeline runs can't be started concurrently
  - an explicit, opt-in reset that wipes intermediate files

Usage (all output is a single JSON object on stdout, meant to be read by a
backend process, e.g. the Express API server):
    python webapp/orchestrator.py --status            # current status of all 11 stages
    python webapp/orchestrator.py --run                # resume from first non-done stage (blocks until done/error)
    python webapp/orchestrator.py --run --from 3        # force-resume starting at stage 3 regardless of checkpoints
    python webapp/orchestrator.py --reset --confirm     # wipe all intermediate files (requires --confirm)
    python webapp/orchestrator.py --qc                  # parsed QC report, if available
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from run import STAGES  # noqa: E402  (reuses run.py's stage registry, does not duplicate it)
from lib import image_manifest as manifest_lib  # noqa: E402
from stages import stage_7_generate_images  # noqa: E402
from stages.utils import get_logger, get_path, load_config  # noqa: E402

WEBAPP_DIR = Path(__file__).resolve().parent
STATUS_DIR = WEBAPP_DIR / "status"
LOCK_PATH = STATUS_DIR / "pipeline.lock"
# Checked between stages (and, for stage 7 specifically, between individual
# image requests) so "Стоп" can interrupt a full pipeline run without killing
# the process — in-flight work finishes normally, nothing new is started.
STOP_FLAG_PATH = STATUS_DIR / "pipeline_stop.flag"


# ---------------------------------------------------------------------------
# Status file helpers (source of truth for "did stage N run via the web UI,
# and did it succeed?"). Written atomically (tmp file + rename) to avoid a
# poller ever reading a half-written file.
# ---------------------------------------------------------------------------

def _status_path(stage_num: int) -> Path:
    return STATUS_DIR / f"stage_{stage_num}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, path)


def write_stage_status(
    stage_num: int,
    status: str,
    error: str | None = None,
    result: Any = None,
    progress: float | None = None,
    progress_message: str | None = None,
) -> None:
    _atomic_write_json(
        _status_path(stage_num),
        {
            "stage": stage_num,
            "status": status,  # "running" | "done" | "error"
            "error": error,
            "result": result,
            "progress": progress,
            "progress_message": progress_message,
            "updated_at": time.time(),
        },
    )


def read_stage_status(stage_num: int) -> dict[str, Any] | None:
    path = _status_path(stage_num)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def clear_stage_status(stage_num: int) -> None:
    path = _status_path(stage_num)
    if path.exists():
        path.unlink()


# ---------------------------------------------------------------------------
# Lock file (prevents two concurrent pipeline runs; detects a crashed run).
# ---------------------------------------------------------------------------

def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire_lock() -> bool:
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    if LOCK_PATH.exists():
        try:
            data = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
            if _pid_alive(int(data.get("pid", -1))):
                return False
        except Exception:
            pass
    _atomic_write_json(LOCK_PATH, {"pid": os.getpid(), "started_at": time.time()})
    return True


def release_lock() -> None:
    if LOCK_PATH.exists():
        LOCK_PATH.unlink()


def _stop_requested() -> bool:
    return STOP_FLAG_PATH.exists()


def cmd_stop() -> dict[str, Any]:
    if not lock_holder_alive():
        return {"ok": False, "error": "Пайплайн не выполняется"}
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    STOP_FLAG_PATH.touch()
    return {
        "ok": True,
        "message": "Остановка запрошена — текущая стадия (и, если это генерация картинок, "
                    "уже запущенные запросы) завершится, дальше пайплайн не пойдёт",
    }


def lock_holder_alive() -> bool:
    if not LOCK_PATH.exists():
        return False
    try:
        data = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        return _pid_alive(int(data.get("pid", -1)))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Checkpoint detection: is stage N's output on disk already valid, even if
# the web UI never ran it (e.g. it was run earlier via the CLI)?
# ---------------------------------------------------------------------------

def _valid_json_list(path: Path) -> list | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, list) else None


def checkpoint_valid(stage_num: int, cfg: dict[str, Any]) -> tuple[bool, str]:
    """Returns (is_valid, reason). reason explains why not valid, for display."""
    try:
        if stage_num == 1:
            chunks = sorted(get_path(cfg, "stage_1_dir").glob("chunk_*.txt"))
            if not chunks:
                return False, "no chunk files"
            if any(c.stat().st_size == 0 for c in chunks):
                return False, "an empty chunk file exists"
            return True, ""

        if stage_num == 2:
            chunks = sorted(get_path(cfg, "stage_1_dir").glob("chunk_*.txt"))
            if not chunks:
                return False, "stage 1 has no chunks yet"
            audio_dir = get_path(cfg, "stage_2_dir")
            for chunk in chunks:
                audio_path = audio_dir / f"{chunk.stem}.mp3"
                if not audio_path.exists() or audio_path.stat().st_size == 0:
                    return False, f"missing/empty audio for {chunk.name}"
            return True, ""

        if stage_num == 3:
            path = get_path(cfg, "stage_3_dir") / "full_audio_raw.mp3"
            if not path.exists() or path.stat().st_size == 0:
                return False, "full_audio_raw.mp3 missing or empty"
            return True, ""

        if stage_num == 4:
            path = get_path(cfg, "stage_4_dir") / "full_audio_final.mp3"
            if not path.exists() or path.stat().st_size == 0:
                return False, "full_audio_final.mp3 missing or empty"
            return True, ""

        if stage_num == 5:
            path = get_path(cfg, "stage_5_dir") / "word_timestamps.json"
            data = _valid_json_list(path)
            if data is None:
                return False, "word_timestamps.json missing or not valid JSON"
            return True, ""  # an empty list is a legitimate result (placeholder/silent audio)

        if stage_num == 6:
            path = get_path(cfg, "stage_6_dir") / "prompts.json"
            data = _valid_json_list(path)
            if data is None:
                return False, "prompts.json missing or not valid JSON"
            if len(data) == 0:
                return False, "prompts.json has zero prompts"
            return True, ""

        if stage_num == 7:
            # Stage 7 now reads a user-supplied numbered prompt document (not
            # stage 6's speech-timed prompts.json — that sync is a later,
            # explicitly out-of-scope stage) and tracks progress in
            # manifest.json (lib/image_manifest.py), not images_metadata.json.
            manifest = _valid_json_list(get_path(cfg, "stage_7_dir") / "manifest.json")
            if manifest is None:
                return False, "manifest.json missing or not valid JSON — run image generation from the Картинки tab"
            if len(manifest) == 0:
                return False, "manifest.json has zero entries"
            images_dir = get_path(cfg, "stage_7_dir")
            for entry in manifest:
                if entry.get("status") != "completed":
                    return False, f"prompt #{entry.get('index')} is not completed ({entry.get('status')})"
                img_path = images_dir / str(entry.get("local_path") or "")
                if not img_path.exists() or img_path.stat().st_size == 0:
                    return False, f"missing/empty image for prompt #{entry.get('index')}"
            return True, ""

        if stage_num == 8:
            path = get_path(cfg, "stage_8_dir") / "timeline.json"
            data = _valid_json_list(path)
            if data is None:
                return False, "timeline.json missing or not valid JSON"
            if len(data) == 0:
                return False, "timeline.json has zero entries"
            return True, ""

        if stage_num == 9:
            path = get_path(cfg, "stage_9_dir") / "draft.mp4"
            if not path.exists() or path.stat().st_size == 0:
                return False, "draft.mp4 missing or empty"
            return True, ""

        if stage_num == 10:
            export_cfg = cfg["stage_10_export"]
            path = get_path(cfg, "output_dir") / export_cfg["video_filename"]
            if not path.exists() or path.stat().st_size == 0:
                return False, "final video missing or empty"
            return True, ""

        if stage_num == 11:
            qc_cfg = cfg["stage_11_qc"]
            path = get_path(cfg, "output_dir") / qc_cfg["report_filename"]
            if not path.exists() or path.stat().st_size == 0:
                return False, "qc_report.txt missing or empty"
            return True, ""
    except Exception as exc:  # a checkpoint check should never crash the poller
        return False, f"checkpoint check failed: {exc}"

    return False, "unknown stage"


def _warning_for_stage(stage_num: int, recorded: dict[str, Any] | None) -> str | None:
    """Return a human-readable warning when a stage completed but used fallbacks/placeholders.

    Returns None if the stage is genuinely clean, or if no recorded result is
    available to inspect (edge case: stage was run via CLI, not web UI).
    """
    if not recorded:
        return None
    result = recorded.get("result") or {}

    if stage_num == 2:
        if result.get("fallback_mode"):
            fc = result.get("fallback_count", 0)
            return f"Озвучка: {fc} чанк(ов) — заглушка вместо реальной озвучки (нет VOICER_API_KEY)"

    if stage_num == 7:
        failed = result.get("failed", 0)
        total = result.get("total", 0)
        if failed:
            return f"{failed}/{total} промт(ов) завершились с ошибкой — см. раздел «Картинки» в веб-интерфейсе"

    return None


def effective_status(stage_num: int, cfg: dict[str, Any]) -> dict[str, Any]:
    """Combine the status file (if any), lock liveness, and on-disk checkpoint
    detection into one display-ready status for a stage.

    The files on disk are always the final authority for "done": even if a
    status file says "done" from an earlier run, we re-check the checkpoint
    every time, so externally deleted/corrupted output is never shown as
    done. The status file's job is only to (a) show "running" while a
    stage is in flight and (b) carry a human-readable error message when a
    stage failed and left no (or partial) valid output.
    """
    label, _ = STAGES[stage_num]
    recorded = read_stage_status(stage_num)

    if recorded and recorded.get("status") == "running":
        if lock_holder_alive():
            return {
                "stage": stage_num,
                "label": label,
                "status": "running",
                "error": None,
                "progress": recorded.get("progress"),
                "progress_message": recorded.get("progress_message"),
            }
        # The process that was running this stage is gone (crashed/killed)
        # without cleaning up -- do not leave the UI stuck on a spinner.
        write_stage_status(stage_num, "error", error="Процесс пайплайна был прерван (аварийно завершён) во время этой стадии.")
        recorded = read_stage_status(stage_num)

    valid, reason = checkpoint_valid(stage_num, cfg)
    if valid:
        warning = _warning_for_stage(stage_num, recorded)
        if warning:
            return {"stage": stage_num, "label": label, "status": "warning", "error": None, "warning": warning}
        return {"stage": stage_num, "label": label, "status": "done", "error": None}

    if recorded and recorded.get("status") == "error":
        return {"stage": stage_num, "label": label, "status": "error", "error": recorded.get("error")}

    return {"stage": stage_num, "label": label, "status": "idle", "error": None}


def full_status(cfg: dict[str, Any]) -> dict[str, Any]:
    stages = [effective_status(n, cfg) for n in sorted(STAGES)]
    running = lock_holder_alive()
    return {"running": running, "stages": stages}


def determine_resume_stage(cfg: dict[str, Any]) -> int:
    for stage_num in sorted(STAGES):
        status = effective_status(stage_num, cfg)
        if status["status"] != "done":
            return stage_num
    return max(STAGES) + 1  # everything already done


# ---------------------------------------------------------------------------
# Running the pipeline
# ---------------------------------------------------------------------------

def _stage7_progress_updater(stage_num: int):
    """on_update callback passed to run_generation() when stage 7 runs as part
    of the full pipeline — mirrors stage 2's live-progress convention so the
    Pipeline tab shows a percentage/message while images are generating."""
    def on_update(entries: list[dict[str, Any]]) -> None:
        summary = manifest_lib.summarize(entries)
        total = summary.get("total") or 0
        progress = (summary["completed"] / total) if total else 0.0
        msg = f"Картинки: {summary['completed']}/{total} готово"
        if summary["failed"]:
            msg += f", {summary['failed']} ошибок"
        write_stage_status(stage_num, "running", result=summary, progress=progress, progress_message=msg)
    return on_update


def run_pipeline(cfg: dict[str, Any], force_from: int | None = None) -> int:
    if not acquire_lock():
        print(json.dumps({"ok": False, "error": "Пайплайн уже выполняется"}))
        return 1

    if STOP_FLAG_PATH.exists():
        STOP_FLAG_PATH.unlink()

    logger = get_logger(cfg)
    try:
        start_stage = force_from if force_from is not None else determine_resume_stage(cfg)
        if start_stage > max(STAGES):
            print(json.dumps({"ok": True, "message": "Все стадии уже выполнены"}))
            return 0

        for stage_num in sorted(n for n in STAGES if n >= start_stage):
            if _stop_requested():
                logger.info("Остановка запрошена — пайплайн приостановлен перед стадией %d", stage_num)
                print(json.dumps({"ok": True, "stopped": True, "stopped_before_stage": stage_num}))
                return 0

            label, fn = STAGES[stage_num]
            write_stage_status(stage_num, "running")
            logger.info("=== webapp stage_%d START: %s ===", stage_num, label)
            try:
                if stage_num == 7:
                    # Stage 7 alone supports a mid-batch stop flag (in-flight
                    # Atlas Cloud requests finish, no new ones are dispatched)
                    # — reuse the exact same underlying function the standalone
                    # image-gen job controller uses, just with the pipeline's
                    # own stop flag and status file.
                    result = stage_7_generate_images.run_generation(
                        cfg, stop_flag_path=STOP_FLAG_PATH, on_update=_stage7_progress_updater(stage_num)
                    )
                    if _stop_requested():
                        # Stopped mid-batch: clear the recorded status so the
                        # UI falls back to checkpoint-based "idle", not a
                        # scary error — this was a deliberate stop, not a failure.
                        clear_stage_status(stage_num)
                        logger.info("Остановка запрошена во время генерации картинок — стадия 7 приостановлена")
                        print(json.dumps({"ok": True, "stopped": True, "stopped_before_stage": stage_num}))
                        return 0
                else:
                    result = fn(cfg)
                write_stage_status(stage_num, "done", result=result)
                logger.info("=== webapp stage_%d SUCCESS: %s ===", stage_num, result)
            except Exception as exc:
                logger.exception("=== webapp stage_%d FAILED ===", stage_num)
                write_stage_status(stage_num, "error", error=f"{type(exc).__name__}: {exc}")
                print(json.dumps({"ok": False, "failed_stage": stage_num, "error": str(exc)}))
                return 1

        print(json.dumps({"ok": True, "message": "Пайплайн завершён успешно"}))
        return 0
    finally:
        if STOP_FLAG_PATH.exists():
            STOP_FLAG_PATH.unlink()
        release_lock()


# ---------------------------------------------------------------------------
# Reset (explicit, opt-in only -- never called automatically)
# ---------------------------------------------------------------------------

def reset_all(cfg: dict[str, Any]) -> dict[str, Any]:
    if lock_holder_alive():
        return {"ok": False, "error": "Нельзя сбросить пайплайн, пока он выполняется"}

    dirs_to_clear = [
        get_path(cfg, "stage_1_dir"), get_path(cfg, "stage_2_dir"),
        get_path(cfg, "stage_3_dir"), get_path(cfg, "stage_4_dir"),
        get_path(cfg, "stage_5_dir"), get_path(cfg, "stage_6_dir"),
        get_path(cfg, "stage_7_dir"), get_path(cfg, "stage_8_dir"),
        get_path(cfg, "stage_9_dir"), get_path(cfg, "output_dir"),
    ]
    for d in dirs_to_clear:
        if not d.exists():
            continue
        for child in d.iterdir():
            if child.name == ".gitkeep":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()

    for stage_num in STAGES:
        clear_stage_status(stage_num)

    return {"ok": True, "message": "Все промежуточные файлы удалены"}


# ---------------------------------------------------------------------------
# QC summary
# ---------------------------------------------------------------------------

def qc_summary(cfg: dict[str, Any]) -> dict[str, Any]:
    qc_cfg = cfg["stage_11_qc"]
    export_cfg = cfg["stage_10_export"]
    report_path = get_path(cfg, "output_dir") / qc_cfg["report_filename"]
    video_path = get_path(cfg, "output_dir") / export_cfg["video_filename"]
    if not report_path.exists():
        return {"available": False}
    return {
        "available": True,
        "report_text": report_path.read_text(encoding="utf-8"),
        "video_available": video_path.exists() and video_path.stat().st_size > 0,
        "video_filename": export_cfg["video_filename"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Web UI checkpoint/status orchestrator")
    parser.add_argument("--config", default=None)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--from", dest="from_stage", type=int, default=None)
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--qc", action="store_true")
    args = parser.parse_args()

    cfg = load_config(args.config)

    if args.status:
        print(json.dumps(full_status(cfg), ensure_ascii=False))
        return 0

    if args.reset:
        if not args.confirm:
            print(json.dumps({"ok": False, "error": "Сброс требует явного подтверждения (--confirm)"}))
            return 1
        print(json.dumps(reset_all(cfg), ensure_ascii=False))
        return 0

    if args.qc:
        print(json.dumps(qc_summary(cfg), ensure_ascii=False))
        return 0

    if args.stop:
        print(json.dumps(cmd_stop(), ensure_ascii=False))
        return 0

    if args.run:
        return run_pipeline(cfg, force_from=args.from_stage)

    parser.error("one of --status, --run, --stop, --reset, --qc is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
