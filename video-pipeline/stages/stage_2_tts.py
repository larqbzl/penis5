"""Stage 2 — text-to-speech via Voicer API (https://voicer.mat3u.com/api/v1).

Credentials come from environment variables (Replit Secrets):
  VOICER_API_KEY  — Bearer token for all Voicer API calls.

If VOICER_API_KEY is not set this stage raises immediately with a clear error
rather than silently producing silence — so the operator knows what to fix.

Flow:
  1. Read all chunk files from stage_1_dir, concatenate into a single text body
     (Voicer supports up to 1 000 000 chars with its own smart splitting).
  2. POST /voice/synthesize → receive task_id.
  3. Poll GET /voice/status/{task_id} every 2-3 s; write progress to the
     status file so the web UI can display it.
  4. On completed → GET /voice/download/{task_id} → save as chunk_001.mp3
     (single file; downstream stages see exactly one audio file, which is fine).
  5. Propagate API error messages verbatim to the UI (no generic "error").

Error handling:
  401 → clear message about invalid API key
  403 → clear message about exhausted Voicer subscription limit
  429 → exponential back-off: 5 s → 15 s → 30 s, max 3 retries, then error
  timeout (30 s per request) → clear message, not an infinite hang
  censored → stopped with details of blocked chunks for manual review
  failed → propagates API's own error_message string
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import requests

from stages.secrets import get_secret
from stages.utils import get_logger, get_path

BASE_URL = "https://voicer.mat3u.com/api/v1"
REQUEST_TIMEOUT = 30          # seconds per HTTP call
POLL_INTERVAL_MIN = 2.0       # seconds between status polls
POLL_INTERVAL_MAX = 3.0       # randomised slightly to avoid lock-step
MAX_429_RETRIES = 3
RETRY_DELAYS = [5, 15, 30]    # seconds for each 429 retry


# ---------------------------------------------------------------------------
# Progress reporting into the orchestrator status file so the web UI shows
# a percentage while Voicer is processing.
# ---------------------------------------------------------------------------

_STATUS_FILE: Path | None = None


def _init_status_file() -> None:
    global _STATUS_FILE
    webapp_status = Path(__file__).resolve().parent.parent / "webapp" / "status"
    _STATUS_FILE = webapp_status / "stage_2.json"


def _write_progress(progress: float, message: str = "") -> None:
    """Atomically update the running status file with current progress (0.0–1.0)."""
    if _STATUS_FILE is None or not _STATUS_FILE.exists():
        return
    try:
        data = json.loads(_STATUS_FILE.read_text(encoding="utf-8"))
        data["progress"] = round(progress, 3)
        data["progress_message"] = message
        data["updated_at"] = time.time()
        tmp = _STATUS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _STATUS_FILE)
    except Exception:
        pass  # progress update is best-effort; never crash the stage


# ---------------------------------------------------------------------------
# Resumable-task bookkeeping — Voicer synthesis is one paid request for the
# whole script. If the process is killed while polling/downloading, we must
# not silently re-pay for a new synthesis on the next run: we persist the
# task_id (keyed by a hash of the exact text sent) and resume polling that
# same task instead.
# ---------------------------------------------------------------------------

def _task_file(out_dir: Path) -> Path:
    return out_dir / "voicer_task.json"


def _load_pending_task(out_dir: Path, text_hash: str) -> str | None:
    path = _task_file(out_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if data.get("text_hash") != text_hash:
        return None  # script changed since the pending task was created — stale, don't resume it
    task_id = data.get("task_id")
    return str(task_id) if task_id else None


def _save_pending_task(out_dir: Path, task_id: str, text_hash: str) -> None:
    tmp = _task_file(out_dir).with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"task_id": task_id, "text_hash": text_hash, "created_at": time.time()}, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp, _task_file(out_dir))


def _clear_pending_task(out_dir: Path) -> None:
    path = _task_file(out_dir)
    if path.exists():
        path.unlink()


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _request_with_retry(
    method: str, url: str, api_key: str, **kwargs: Any
) -> requests.Response:
    """Execute an HTTP request, retrying on 429 with exponential back-off.

    Raises a descriptive RuntimeError for 401, 403, and exhausted 429 retries.
    Raises requests.Timeout if the request takes longer than REQUEST_TIMEOUT.
    """
    kwargs.setdefault("timeout", REQUEST_TIMEOUT)
    last_exc: Exception | None = None

    for attempt in range(MAX_429_RETRIES + 1):
        try:
            resp = requests.request(method, url, headers=_headers(api_key), **kwargs)
        except requests.Timeout as exc:
            raise RuntimeError(
                f"Запрос к Voicer API завис и был прерван по таймауту ({REQUEST_TIMEOUT} с): {url}"
            ) from exc

        if resp.status_code == 401:
            raise RuntimeError(
                "Voicer API вернул 401 — неверный API-ключ. "
                "Проверьте секрет VOICER_API_KEY в Replit Secrets."
            )
        if resp.status_code == 403:
            raise RuntimeError(
                "Voicer API вернул 403 — исчерпан лимит подписки Voicer. "
                "Пополните или обновите тарифный план, затем повторите запуск."
            )
        if resp.status_code == 429:
            if attempt < MAX_429_RETRIES:
                delay = RETRY_DELAYS[attempt]
                last_exc = RuntimeError(f"429 Too Many Requests (попытка {attempt + 1})")
                time.sleep(delay)
                continue
            raise RuntimeError(
                f"Voicer API возвращает 429 (превышен лимит запросов) "
                f"после {MAX_429_RETRIES} попыток. Попробуйте позднее."
            )

        resp.raise_for_status()
        return resp

    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Voicer API steps
# ---------------------------------------------------------------------------

def _synthesize(text: str, api_key: str, voicer_cfg: dict[str, Any]) -> str:
    """POST /voice/synthesize and return task_id."""
    vs = voicer_cfg["voice_settings"]
    payload = {
        "text": text,
        "voice_id": voicer_cfg["voice_id"],
        "model_id": voicer_cfg["model_id"],
        "voice_settings": {
            "stability": float(vs["stability"]),
            "similarity_boost": float(vs["similarity_boost"]),
            "style": float(vs["style"]),
            "use_speaker_boost": bool(vs["use_speaker_boost"]),
            "speed": float(vs["speed"]),
        },
        "split_type": "smart",
        "max_chunk_length": int(voicer_cfg["max_chunk_length"]),
        "split_output": False,
        "auto_pause_enabled": bool(voicer_cfg["auto_pause_enabled"]),
        "auto_pause_duration": float(voicer_cfg["auto_pause_duration"]),
        "auto_pause_frequency": int(voicer_cfg["auto_pause_frequency"]),
    }
    resp = _request_with_retry("POST", f"{BASE_URL}/voice/synthesize", api_key, json=payload)
    data = resp.json()
    task_id = data.get("task_id") or data.get("id")
    if not task_id:
        raise RuntimeError(f"Voicer не вернул task_id. Ответ: {data}")
    return str(task_id)


def _poll_until_done(
    task_id: str, api_key: str, logger: Any
) -> dict[str, Any]:
    """Poll /voice/status/{task_id} until terminal state; return the final response body."""
    import random as _random
    url = f"{BASE_URL}/voice/status/{task_id}"

    while True:
        resp = _request_with_retry("GET", url, api_key)
        data = resp.json()
        status = (data.get("status") or "").lower()

        if status in ("pending", "processing"):
            progress = float(data.get("progress") or 0.0)
            chunks_done = data.get("chunks_completed", "?")
            chunks_total = data.get("chunks_total", "?")
            pct = int(progress * 100)
            msg = f"Voicer обрабатывает: {pct}% (чанки {chunks_done}/{chunks_total})"
            logger.info("stage_2: %s", msg)
            _write_progress(progress * 0.9, msg)  # reserve last 10% for download
            sleep_sec = _random.uniform(POLL_INTERVAL_MIN, POLL_INTERVAL_MAX)
            time.sleep(sleep_sec)
            continue

        if status == "completed":
            _write_progress(0.9, "Озвучка завершена, скачиваем аудио…")
            return data

        if status == "censored":
            blocked = data.get("blocked_chunks") or []
            details = "; ".join(
                f"[{b.get('index', '?')}] «{b.get('text', '')[:80]}…»" for b in blocked
            )
            raise RuntimeError(
                f"Voicer: часть текста заблокирована внутренней цензурой ElevenLabs. "
                f"Заблокированные фрагменты ({len(blocked)} шт.): {details}. "
                f"Исправьте текст вручную и перезапустите стадию 2."
            )

        if status == "failed":
            error_msg = data.get("error_message") or data.get("error") or str(data)
            raise RuntimeError(f"Voicer сообщил об ошибке озвучки: {error_msg}")

        # Unknown status — log and keep waiting (forward-compatible)
        logger.warning("stage_2: неизвестный статус Voicer «%s», продолжаем ожидание", status)
        time.sleep(POLL_INTERVAL_MAX)


def _download_audio(task_id: str, api_key: str) -> bytes:
    """GET /voice/download/{task_id} → raw MP3 bytes."""
    resp = _request_with_retry("GET", f"{BASE_URL}/voice/download/{task_id}", api_key)
    content = resp.content
    if not content:
        raise RuntimeError("Voicer вернул пустой аудиофайл при скачивании.")
    return content


# ---------------------------------------------------------------------------
# Stage entry point
# ---------------------------------------------------------------------------

def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    _init_status_file()

    in_dir = get_path(cfg, "stage_1_dir")
    out_dir = get_path(cfg, "stage_2_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    api_key = get_secret("VOICER_API_KEY")
    if not api_key:
        raise RuntimeError(
            "VOICER_API_KEY не задан. "
            "Введите ключ во вкладке «API Keys» в веб-интерфейсе и перезапустите стадию 2."
        )

    voicer_cfg = cfg["stage_2_voicer"]

    chunk_files = sorted(in_dir.glob("chunk_*.txt"))
    if not chunk_files:
        raise FileNotFoundError(f"Нет чанков в {in_dir}; сначала запустите стадию 1")

    # Concatenate all chunks into one text for a single Voicer request.
    # (Voicer supports up to 1 000 000 chars with its own smart split_type=smart.)
    full_text = "\n\n".join(f.read_text(encoding="utf-8") for f in chunk_files)
    text_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()
    logger.info(
        "stage_2: объединяем %d чанк(ов) в один запрос к Voicer (%d символов)",
        len(chunk_files), len(full_text),
    )

    task_id = _load_pending_task(out_dir, text_hash)
    if task_id:
        logger.info(
            "stage_2: найдена незавершённая задача Voicer (task_id=%s) для того же текста — "
            "продолжаем ожидание вместо повторной (платной) отправки на синтез",
            task_id,
        )
        _write_progress(0.05, f"Возобновляем ожидание задачи Voicer (id={task_id})…")
    else:
        _write_progress(0.0, "Создаём задачу озвучки в Voicer…")
        logger.info("stage_2: POST /voice/synthesize …")
        task_id = _synthesize(full_text, api_key, voicer_cfg)
        _save_pending_task(out_dir, task_id, text_hash)
        logger.info("stage_2: task_id = %s", task_id)
        _write_progress(0.05, f"Задача создана (id={task_id}), ожидаем завершения…")

    try:
        _poll_until_done(task_id, api_key, logger)
    except Exception:
        # A hard failure (censored/failed/exhausted retries) means this task_id
        # will never succeed — drop it so the next run starts a fresh synthesis
        # instead of retrying a dead task forever.
        _clear_pending_task(out_dir)
        raise

    logger.info("stage_2: скачиваем аудио (task_id=%s) …", task_id)
    audio_bytes = _download_audio(task_id, api_key)

    # Save as chunk_001.mp3 so stage_3 (stitch) finds exactly one audio file.
    out_path = out_dir / "chunk_001.mp3"
    out_path.write_bytes(audio_bytes)
    _clear_pending_task(out_dir)
    _write_progress(1.0, "Аудио сохранено")

    logger.info(
        "stage_2: аудио сохранено → %s (%d байт)", out_path.name, len(audio_bytes)
    )
    return {
        "task_id": task_id,
        "audio_bytes": len(audio_bytes),
        "text_chars": len(full_text),
        "chunk_files_merged": len(chunk_files),
    }
