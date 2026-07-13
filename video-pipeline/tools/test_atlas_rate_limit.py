#!/usr/bin/env python3
"""Empirical Atlas Cloud concurrency/rate-limit probe.

Atlas Cloud does not publicly document a rate limit or max concurrency, so
per the stage 7 spec this MUST be run once (and re-run if it ever starts
misbehaving) before pointing a full 300-400 image batch at the API — the
config's `max_concurrent_requests` default should be set based on this
script's findings, not guessed.

Sends small batches of cheap/fast test prompts at increasing concurrency
(5 -> 10 -> 20 by default) and reports at which level 429s start appearing.
Uses the exact same request parameters as production (model/size/quality)
so pricing/behavior matches, but a trivial prompt and REAL reference URLs
(reads webapp/references.json — upload the 3 references first).

Usage (from video-pipeline/):
    python tools/test_atlas_rate_limit.py
    python tools/test_atlas_rate_limit.py --levels 5,10,20,30
    python tools/test_atlas_rate_limit.py --batch-size 8

Writes a JSON report to webapp/status/atlas_rate_limit_test.json and prints
a human-readable summary — copy the summary into README.md's "Atlas Cloud
concurrency test result" section after running.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from lib import atlas_cloud_client as atlas  # noqa: E402
from lib.references import load_reference_urls  # noqa: E402
from stages.secrets import get_secret  # noqa: E402
from stages.utils import load_config  # noqa: E402

TEST_PROMPT = "A single plain grey square, no text, no detail — rate-limit test image."


def _one_request(api_key: str, request_cfg: dict, reference_urls: list[str]) -> dict:
    t0 = time.monotonic()
    try:
        pred_id = atlas.generate_image(
            TEST_PROMPT, reference_urls, api_key, request_cfg, retry_cfg={"max_retries": 0}
        )
        return {"ok": True, "prediction_id": pred_id, "elapsed_sec": round(time.monotonic() - t0, 2)}
    except atlas.AtlasCloudError as exc:
        msg = str(exc)
        return {
            "ok": False,
            "error": msg,
            "was_429": "429" in msg,
            "elapsed_sec": round(time.monotonic() - t0, 2),
        }


def run_level(concurrency: int, api_key: str, request_cfg: dict, reference_urls: list[str]) -> dict:
    print(f"--- testing concurrency={concurrency} ---")
    results = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(_one_request, api_key, request_cfg, reference_urls) for _ in range(concurrency)]
        for fut in as_completed(futures):
            results.append(fut.result())

    ok_count = sum(1 for r in results if r["ok"])
    err_429_count = sum(1 for r in results if not r["ok"] and r.get("was_429"))
    other_errors = [r["error"] for r in results if not r["ok"] and not r.get("was_429")]
    summary = {
        "concurrency": concurrency,
        "requests_sent": len(results),
        "succeeded": ok_count,
        "rate_limited_429": err_429_count,
        "other_errors": other_errors,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", default="5,10,20", help="comma-separated concurrency levels to test")
    args = parser.parse_args()

    cfg = load_config()
    images_cfg = cfg["stage_7_images"]
    request_cfg = images_cfg["atlas_request"]

    api_key = get_secret("ATLAS_CLOUD_API_KEY")
    if not api_key:
        print("ATLAS_CLOUD_API_KEY не задан — тест не может обратиться к реальному API.", file=sys.stderr)
        return 1

    reference_urls = load_reference_urls()
    levels = [int(x) for x in args.levels.split(",")]

    all_results = []
    first_429_level = None
    for level in levels:
        summary = run_level(level, api_key, request_cfg, reference_urls)
        all_results.append(summary)
        if summary["rate_limited_429"] > 0 and first_429_level is None:
            first_429_level = level
        time.sleep(5)  # brief cooldown between levels

    report = {
        "tested_at": time.time(),
        "levels_tested": levels,
        "first_429_at_concurrency": first_429_level,
        "recommendation": (
            f"max_concurrent_requests should stay below {first_429_level} "
            f"(429s started appearing at concurrency={first_429_level})"
            if first_429_level
            else f"no 429s observed up to concurrency={levels[-1]} — test higher levels before trusting a large default"
        ),
        "results": all_results,
    }

    status_dir = PROJECT_ROOT / "webapp" / "status"
    status_dir.mkdir(parents=True, exist_ok=True)
    (status_dir / "atlas_rate_limit_test.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("\n=== SUMMARY ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
