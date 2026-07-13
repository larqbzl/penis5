"""Stage 10 — package the final deliverable for CapCut import.

Pure logic + a plain ffmpeg copy: takes stage 9's draft, copies it into
output/final_for_capcut/ under its final filename, and (optionally) writes
an .srt subtitle file derived from the word timestamps so CapCut can import
captions alongside the video.
"""
from __future__ import annotations

import json
import shutil
from typing import Any

from stages.utils import ensure_dir, format_srt_timestamp, get_logger, get_path


def build_srt(words: list[dict[str, Any]], max_chars: int) -> str:
    lines = []
    index = 1
    current_words: list[dict[str, Any]] = []
    current_len = 0

    def flush():
        nonlocal index, current_words, current_len
        if not current_words:
            return
        start = current_words[0]["start"]
        end = current_words[-1]["end"]
        text = " ".join(w["word"] for w in current_words)
        lines.append(str(index))
        lines.append(f"{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}")
        lines.append(text)
        lines.append("")
        index += 1
        current_words = []
        current_len = 0

    for word in words:
        word_len = len(word["word"]) + 1
        if current_words and current_len + word_len > max_chars:
            flush()
        current_words.append(word)
        current_len += word_len

    flush()
    return "\n".join(lines)


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    draft_dir = get_path(cfg, "stage_9_dir")
    alignment_dir = get_path(cfg, "stage_5_dir")
    out_dir = ensure_dir(get_path(cfg, "output_dir"))

    draft_path = draft_dir / "draft.mp4"
    if not draft_path.exists():
        raise FileNotFoundError(f"{draft_path} not found; run stage 9 first")

    export_cfg = cfg["stage_10_export"]
    final_video_path = out_dir / export_cfg["video_filename"]
    shutil.copyfile(draft_path, final_video_path)
    logger.info("stage_10: copied draft to %s", final_video_path.name)

    srt_path = None
    if export_cfg.get("write_srt", True):
        words_path = alignment_dir / "word_timestamps.json"
        if words_path.exists():
            words = json.loads(words_path.read_text(encoding="utf-8"))
            srt_text = build_srt(words, int(export_cfg["max_chars_per_subtitle"]))
            srt_path = out_dir / export_cfg["srt_filename"]
            srt_path.write_text(srt_text, encoding="utf-8")
            logger.info("stage_10: wrote %s", srt_path.name)
        else:
            logger.warning("stage_10: %s missing, skipping subtitle export", words_path)

    return {
        "final_video_path": str(final_video_path),
        "srt_path": str(srt_path) if srt_path else None,
    }
