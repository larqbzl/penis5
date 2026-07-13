"""Stage 7 — generate one image per prompt via Atlas Cloud (fully replaces
the previous FastGen integration — FastGen was never actually wired up with
a real key and only ever produced placeholders; this is the first real
implementation of this stage).

Credentials come from an environment variable / local-secrets overlay
(never config.yaml):
  ATLAS_CLOUD_API_KEY

If the key is missing, this stage raises immediately with a clear message
(same convention as stage 2/Voicer) rather than silently falling back to
placeholders — at ~300-400 images/video this is real money, so a silent
fallback would be actively misleading.

Prompts come from a user-supplied numbered text document (see
lib/prompts_parser.py), NOT from stage 6's auto-built, speech-timing-based
prompts.json — speech-timed image sync is an explicitly later stage. The
default source path is input/image_prompts.txt, uploaded via the webapp's
"Генерация картинок" section (or dropped in manually for CLI use).

Core guarantees (see lib/image_manifest.py for the on-disk manifest):
  - Output files are named by PROMPT INDEX (image_0001.jpg, ...), never by
    completion order — completion order and index order are unrelated once
    requests run concurrently.
  - Resumable: re-running with the same prompts file skips already-
    completed entries instead of re-paying for them.
  - Stoppable mid-batch via a stop-flag file (checked by the webapp
    orchestrator; in-flight requests are allowed to finish, no new ones are
    dispatched once the flag is set).
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

# Saved by the webapp whenever the user edits the master-style prompt in the
# "Мастер-промт" section. Read automatically at generation time.
MASTER_PROMPT_PATH = Path(__file__).resolve().parent.parent / "webapp" / "master_prompt.txt"

from lib import atlas_cloud_client as atlas
from lib import image_manifest as manifest_lib
from lib.prompts_parser import parse_numbered_prompts
from lib.references import load_reference_urls
from stages.secrets import get_secret
from stages.utils import get_logger, get_path


def _cost_config(images_cfg: dict[str, Any]) -> float:
    return float(images_cfg.get("cost_per_image_usd", 0.010635))


def _ext_for(output_format: str) -> str:
    return {"jpeg": "jpg", "jpg": "jpg", "png": "png", "webp": "webp"}.get(output_format.lower(), "jpg")


def _generate_one(
    entry: dict[str, Any],
    reference_urls: list[str],
    api_key: str,
    images_cfg: dict[str, Any],
    out_dir: Path,
    logger,
    stop_check: Callable[[], bool],
    master_prompt: str | None = None,
) -> dict[str, Any]:
    """Runs the full generate+poll+download flow for one manifest entry.
    Returns the updated entry (never raises — errors are captured in the
    entry's `error`/`status` fields so one bad prompt doesn't kill the batch).

    If master_prompt is provided, the final prompt sent to Atlas Cloud is:
        {master_prompt}\\n\\n{entry["prompt_text"]}
    """
    request_cfg = images_cfg["atlas_request"]
    retry_cfg = images_cfg.get("retry", {})
    entry = dict(entry)
    entry["status"] = "processing"
    entry["attempts"] = int(entry.get("attempts", 0)) + 1
    entry["created_at"] = time.time()

    # Build final prompt: master style block + scene description
    scene_text = entry["prompt_text"]
    final_prompt = f"{master_prompt}\n\n{scene_text}".strip() if master_prompt else scene_text

    try:
        prediction_id = atlas.generate_image(
            final_prompt, reference_urls, api_key, request_cfg, retry_cfg
        )
        entry["prediction_id"] = prediction_id

        result = atlas.poll_prediction(
            prediction_id,
            api_key,
            retry_cfg=retry_cfg,
            poll_interval_sec=float(images_cfg.get("poll_interval_sec", 2.5)),
            poll_timeout_sec=float(images_cfg.get("poll_timeout_sec", 180.0)),
            stop_check=stop_check,
        )

        if result.get("status") == "aborted":
            entry["status"] = "pending"  # not started counting as failed; can resume
            entry["error"] = None
            return entry

        outputs = result.get("outputs") or []
        if not outputs:
            raise atlas.AtlasCloudError(f"Atlas Cloud завершился без outputs: {result}")
        output_url = outputs[0]
        entry["output_url"] = output_url

        raw_bytes = atlas.download_output(output_url)
        ext = _ext_for(request_cfg["output_format"])
        filename = f"image_{entry['index']:04d}.{ext}"
        (out_dir / filename).write_bytes(raw_bytes)

        entry["local_path"] = filename
        entry["status"] = "completed"
        entry["cost"] = _cost_config(images_cfg)
        entry["completed_at"] = time.time()
        entry["error"] = None
        logger.info("stage_7: image %04d completed (%s)", entry["index"], filename)
    except Exception as exc:
        entry["status"] = "failed"
        entry["error"] = str(exc)
        logger.error("stage_7: image %04d failed (attempt %d): %s", entry["index"], entry["attempts"], exc)

    return entry


def run_generation(
    cfg: dict[str, Any],
    prompts_path: Path | None = None,
    stop_flag_path: Path | None = None,
    on_update: Callable[[list[dict[str, Any]]], None] | None = None,
    master_prompt: str | None = None,
) -> dict[str, Any]:
    """Core batch entry point, shared by `run(cfg)` (CLI/run.py) and the
    webapp orchestrator (background job with stop support)."""
    logger = get_logger(cfg)
    images_cfg = cfg["stage_7_images"]
    out_dir = get_path(cfg, "stage_7_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load master prompt from disk if not supplied explicitly.
    # Saved by the webapp whenever the user edits the "Мастер-промт" field.
    if master_prompt is None and MASTER_PROMPT_PATH.exists():
        _mp = MASTER_PROMPT_PATH.read_text(encoding="utf-8").strip()
        master_prompt = _mp if _mp else None

    api_key = get_secret("ATLAS_CLOUD_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ATLAS_CLOUD_API_KEY не задан. Введите ключ во вкладке «API Keys» "
            "в веб-интерфейсе и перезапустите генерацию."
        )

    prompts_path = prompts_path or (Path(cfg["paths"]["input_script"]).parent / "image_prompts.txt")
    prompts_path = Path(prompts_path)
    if not prompts_path.is_absolute():
        from stages.utils import PROJECT_ROOT
        prompts_path = PROJECT_ROOT / prompts_path
    if not prompts_path.exists():
        raise FileNotFoundError(
            f"Файл с промтами не найден: {prompts_path}. "
            "Загрузите нумерованный список промтов в разделе «Генерация картинок»."
        )

    reference_urls = load_reference_urls()

    prompts = parse_numbered_prompts(prompts_path.read_text(encoding="utf-8"))
    if not prompts:
        raise ValueError(f"Не удалось разобрать ни одного промта из {prompts_path}")

    existing = manifest_lib.load_manifest(out_dir)
    entries = manifest_lib.build_initial_entries(prompts, existing)
    manifest_lib.save_manifest(out_dir, entries)
    if on_update:
        on_update(entries)

    logger.info(
        "stage_7: запускаем генерацию %d промт(ов) (уже завершено ранее: %d)",
        len(entries), sum(1 for e in entries if e["status"] == "completed"),
    )

    def stop_requested() -> bool:
        return stop_flag_path is not None and stop_flag_path.exists()

    entries_by_index = {e["index"]: e for e in entries}
    todo = [e for e in entries if e["status"] != "completed"]

    max_concurrent = int(images_cfg.get("max_concurrent_requests", 4))
    with ThreadPoolExecutor(max_workers=max(1, max_concurrent)) as pool:
        futures = {}
        todo_iter = iter(todo)

        def submit_next() -> bool:
            if stop_requested():
                return False
            try:
                nxt = next(todo_iter)
            except StopIteration:
                return False
            fut = pool.submit(
                _generate_one, nxt, reference_urls, api_key, images_cfg, out_dir, logger, stop_requested, master_prompt
            )
            futures[fut] = nxt["index"]
            return True

        # Prime the pool up to max_concurrent, then refill one-in-one-out.
        for _ in range(max_concurrent):
            if not submit_next():
                break

        while futures:
            for fut in list(as_completed(list(futures.keys()), timeout=None)):
                idx = futures.pop(fut)
                updated = fut.result()
                entries_by_index[idx] = updated
                entries = list(entries_by_index.values())
                manifest_lib.save_manifest(out_dir, entries)
                if on_update:
                    on_update(entries)
                submit_next()
                break  # re-evaluate futures dict (mutated) before next as_completed pass

    entries = manifest_lib.load_manifest(out_dir)
    summary = manifest_lib.summarize(entries)
    logger.info(
        "stage_7: завершено — %d/%d готово, %d ошибок, стоимость $%.4f",
        summary["completed"], summary["total"], summary["failed"], summary["total_cost_usd"],
    )
    return summary


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    """Synchronous entry point for `run.py --stage 7` / the STAGES registry.
    Reads prompts from the default input/image_prompts.txt path and blocks
    until the whole batch finishes (no stop support in this direct-CLI path;
    use the webapp orchestrator for stop/resume control from the UI)."""
    return run_generation(cfg)
