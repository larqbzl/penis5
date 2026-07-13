"""Atlas Cloud image-generation client (https://www.atlascloud.ai).

Replaces FastGen as the stage 7 image provider. Two-step async flow:
  1. POST /api/v1/model/generateImage  -> prediction_id
  2. GET  /api/v1/model/prediction/{id} -> poll until completed/succeeded/failed

The exact request body fields (model, size, quality, moderation,
output_format, enable_sync_mode) are price-sensitive and are read verbatim
from config.yaml's `stage_7_images.atlas_request` block — never hardcode a
different value here, and never change them without an explicit user
request (see the comment block above that config section).

Credentials come from the Replit Secret / local-secrets overlay, same
pattern as VOICER_API_KEY:
  ATLAS_CLOUD_API_KEY

Retry policy: exponential backoff on HTTP 429 and 5xx, independent of
whatever concurrency limit turns out to work in practice (see
tools/test_atlas_rate_limit.py for the empirical concurrency probe).
"""
from __future__ import annotations

import time
from typing import Any

import requests

BASE_URL = "https://api.atlascloud.ai/api/v1"
GENERATE_PATH = "/model/generateImage"
PREDICTION_PATH = "/model/prediction/{prediction_id}"

DEFAULT_REQUEST_TIMEOUT = 30       # seconds per HTTP call
DEFAULT_MAX_RETRIES = 5            # for 429 / 5xx
DEFAULT_BACKOFF_BASE_SEC = 2.0      # exponential backoff base
DEFAULT_BACKOFF_MAX_SEC = 60.0


class AtlasCloudError(Exception):
    """Raised for a terminal (non-retryable, or retries-exhausted) API error."""


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }


def _request_with_retry(
    method: str,
    url: str,
    api_key: str,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_base: float = DEFAULT_BACKOFF_BASE_SEC,
    backoff_max: float = DEFAULT_BACKOFF_MAX_SEC,
    timeout: float = DEFAULT_REQUEST_TIMEOUT,
    **kwargs: Any,
) -> requests.Response:
    """Execute an HTTP request, retrying with exponential backoff on 429/5xx.

    Raises AtlasCloudError with a descriptive message for 401/403 (not
    retryable) and once retries on 429/5xx are exhausted.
    """
    last_exc: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            resp = requests.request(method, url, headers=_headers(api_key), timeout=timeout, **kwargs)
        except requests.Timeout as exc:
            last_exc = exc
        except requests.RequestException as exc:
            last_exc = exc
        else:
            if resp.status_code == 401:
                raise AtlasCloudError(
                    "Atlas Cloud вернул 401 — неверный ATLAS_CLOUD_API_KEY. "
                    "Проверьте ключ в настройках веб-интерфейса."
                )
            if resp.status_code == 403:
                raise AtlasCloudError(
                    "Atlas Cloud вернул 403 — доступ запрещён (проверьте подписку/тир)."
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                last_exc = AtlasCloudError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            else:
                resp.raise_for_status()
                return resp

        if attempt < max_retries:
            delay = min(backoff_max, backoff_base * (2 ** attempt))
            time.sleep(delay)
            continue

    raise AtlasCloudError(
        f"Atlas Cloud: превышено число попыток ({max_retries}) для {method} {url}: {last_exc}"
    )


def generate_image(
    prompt: str,
    reference_image_urls: list[str],
    api_key: str,
    request_cfg: dict[str, Any],
    retry_cfg: dict[str, Any] | None = None,
) -> str:
    """POST /model/generateImage. Returns prediction_id.

    `request_cfg` must contain: model, quality, size, moderation,
    output_format, enable_sync_mode — copied verbatim into the request body
    (see config.yaml stage_7_images.atlas_request; these are price-locked).
    """
    retry_cfg = retry_cfg or {}
    body = {
        "model": request_cfg["model"],
        "images": reference_image_urls,
        "prompt": prompt,
        "quality": request_cfg["quality"],
        "size": request_cfg["size"],
        "moderation": request_cfg["moderation"],
        "output_format": request_cfg["output_format"],
        "enable_sync_mode": bool(request_cfg.get("enable_sync_mode", False)),
    }
    resp = _request_with_retry(
        "POST",
        f"{BASE_URL}{GENERATE_PATH}",
        api_key,
        max_retries=int(retry_cfg.get("max_retries", DEFAULT_MAX_RETRIES)),
        backoff_base=float(retry_cfg.get("backoff_base_sec", DEFAULT_BACKOFF_BASE_SEC)),
        backoff_max=float(retry_cfg.get("backoff_max_sec", DEFAULT_BACKOFF_MAX_SEC)),
        timeout=float(retry_cfg.get("request_timeout_sec", DEFAULT_REQUEST_TIMEOUT)),
        json=body,
    )
    payload = resp.json()
    # Per official docs (atlascloud.ai/models/openai/gpt-image-2-developer/edit),
    # the response envelope nests everything under "data":
    #   {"code": 200, "data": {"id": "pred_abc123", "status": "processing", ...}}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    prediction_id = data.get("id") or data.get("prediction_id")
    if not prediction_id:
        raise AtlasCloudError(f"Atlas Cloud не вернул prediction_id. Ответ: {payload}")
    return str(prediction_id)


def poll_prediction(
    prediction_id: str,
    api_key: str,
    retry_cfg: dict[str, Any] | None = None,
    poll_interval_sec: float = 2.5,
    poll_timeout_sec: float = 180.0,
    stop_check: Any = None,
) -> dict[str, Any]:
    """GET /model/prediction/{id} until completed/succeeded or failed.

    Returns the final response dict (contains `outputs` on success, `error`
    on failure). Raises AtlasCloudError on failure or timeout.
    `stop_check` (optional zero-arg callable) lets the caller abort polling
    early (e.g. user pressed Stop) without treating it as an API failure —
    returns {"status": "aborted"} in that case.
    """
    retry_cfg = retry_cfg or {}
    url = f"{BASE_URL}{PREDICTION_PATH.format(prediction_id=prediction_id)}"
    started = time.monotonic()

    while True:
        if stop_check is not None and stop_check():
            return {"status": "aborted"}

        resp = _request_with_retry(
            "GET",
            url,
            api_key,
            max_retries=int(retry_cfg.get("max_retries", DEFAULT_MAX_RETRIES)),
            backoff_base=float(retry_cfg.get("backoff_base_sec", DEFAULT_BACKOFF_BASE_SEC)),
            backoff_max=float(retry_cfg.get("backoff_max_sec", DEFAULT_BACKOFF_MAX_SEC)),
            timeout=float(retry_cfg.get("request_timeout_sec", DEFAULT_REQUEST_TIMEOUT)),
        )
        payload = resp.json()
        # Same "data"-nested envelope as generateImage — see comment there.
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        status = (data.get("status") or "").lower()

        if status in ("completed", "succeeded", "success"):
            return data
        if status == "failed":
            error_msg = data.get("error") or "неизвестная ошибка"
            raise AtlasCloudError(f"Atlas Cloud: генерация прервана ({error_msg})")

        if time.monotonic() - started > poll_timeout_sec:
            raise AtlasCloudError(
                f"Atlas Cloud: превышен таймаут ожидания результата ({poll_timeout_sec:.0f}с) "
                f"для prediction_id={prediction_id}"
            )

        time.sleep(poll_interval_sec)


def download_output(output_url: str, timeout: float = 60.0) -> bytes:
    """Download the generated image bytes from the `outputs[0]` URL."""
    resp = requests.get(output_url, timeout=timeout)
    resp.raise_for_status()
    return resp.content
