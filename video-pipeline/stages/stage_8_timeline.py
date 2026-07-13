"""Stage 8 — build the render timeline.

Pure logic, no external API. Combines prompt timing with the images that
stage 7 actually produced into timeline.json:
[{"image": "001.png", "start": 0.0, "end": 2.6}, ...]
"""
from __future__ import annotations

import json
from typing import Any

from stages.utils import get_logger, get_path


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    prompts_dir = get_path(cfg, "stage_6_dir")
    images_dir = get_path(cfg, "stage_7_dir")
    out_dir = get_path(cfg, "stage_8_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    prompts_path = prompts_dir / "prompts.json"
    if not prompts_path.exists():
        raise FileNotFoundError(f"{prompts_path} not found; run stage 6 first")

    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    min_duration = float(cfg["stage_8_timeline"]["min_image_duration_sec"])

    timeline = []
    for entry in prompts:
        image_path = images_dir / entry["image_file"]
        if not image_path.exists():
            logger.warning("stage_8: %s missing on disk, skipping in timeline", entry["image_file"])
            continue

        start = entry["start"]
        end = max(entry["end"], start + min_duration)
        timeline.append({"image": entry["image_file"], "start": round(start, 3), "end": round(end, 3)})

    out_path = out_dir / "timeline.json"
    out_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")

    total_duration = timeline[-1]["end"] if timeline else 0.0
    logger.info("stage_8: built timeline with %d entries, total %.1fs", len(timeline), total_duration)

    return {"entry_count": len(timeline), "total_duration_sec": total_duration}
