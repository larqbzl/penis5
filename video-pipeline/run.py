#!/usr/bin/env python3
"""CLI entrypoint for the 11-stage video pipeline.

Usage:
    python run.py --stage 4        # run a single stage
    python run.py --all            # run every stage in order, 1..11
    python run.py --all --from 5   # resume the full run starting at stage 5
    python run.py --config other_config.yaml --stage 1

Every stage reads its inputs from disk and writes its outputs to disk, so
any stage can be re-run independently as long as the previous stage's
output files already exist.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stages import (
    stage_1_split_chunks,
    stage_2_tts,
    stage_3_stitch_audio,
    stage_4_trim_pauses,
    stage_5_alignment,
    stage_6_image_prompts,
    stage_7_generate_images,
    stage_8_timeline,
    stage_9_render_video,
    stage_10_export,
    stage_11_qc_report,
)
from stages.utils import get_logger, load_config

STAGES = {
    1: ("split script into TTS chunks", stage_1_split_chunks.run),
    2: ("text-to-speech per chunk", stage_2_tts.run),
    3: ("stitch chunk audio", stage_3_stitch_audio.run),
    4: ("trim/compress pauses", stage_4_trim_pauses.run),
    5: ("word-level alignment (faster-whisper)", stage_5_alignment.run),
    6: ("build image prompts", stage_6_image_prompts.run),
    7: ("generate images (Atlas Cloud)", stage_7_generate_images.run),
    8: ("build render timeline", stage_8_timeline.run),
    9: ("render draft video (ffmpeg)", stage_9_render_video.run),
    10: ("export final deliverable for CapCut", stage_10_export.run),
    11: ("QC report", stage_11_qc_report.run),
}


def run_stage(stage_num: int, cfg: dict) -> bool:
    logger = get_logger(cfg)
    label, fn = STAGES[stage_num]
    logger.info("=== stage_%d START: %s ===", stage_num, label)
    start = time.time()
    try:
        result = fn(cfg)
        elapsed = time.time() - start
        logger.info(
            "=== stage_%d SUCCESS (%.1fs): %s ===", stage_num, elapsed, result
        )
        return True
    except Exception:
        elapsed = time.time() - start
        logger.exception("=== stage_%d FAILED after %.1fs ===", stage_num, elapsed)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the video pipeline stages.")
    parser.add_argument("--config", default=None, help="Path to config.yaml (default: project config.yaml)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--stage", type=int, choices=sorted(STAGES), help="Run a single stage")
    group.add_argument("--all", action="store_true", help="Run every stage in order")
    parser.add_argument("--from", dest="from_stage", type=int, default=1, help="With --all, start at this stage")
    args = parser.parse_args()

    cfg = load_config(args.config)
    logger = get_logger(cfg)

    if args.stage is not None:
        ok = run_stage(args.stage, cfg)
        return 0 if ok else 1

    stages_to_run = [n for n in sorted(STAGES) if n >= args.from_stage]
    logger.info("Running full pipeline: stages %s", stages_to_run)
    for stage_num in stages_to_run:
        if not run_stage(stage_num, cfg):
            logger.error("Pipeline stopped at stage_%d due to failure. Fix and re-run "
                         "with --stage %d, or --all --from %d to resume.", stage_num, stage_num, stage_num)
            return 1

    logger.info("Pipeline completed all stages successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
