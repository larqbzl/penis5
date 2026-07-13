"""Stage 5 — word-level timestamp alignment via faster-whisper.

Runs entirely locally against the final audio track (no paid external API).
Writes stage_5_alignment/word_timestamps.json as a flat list of
{word, start, end} covering the whole track.
"""
from __future__ import annotations

import json
from typing import Any

from stages.utils import get_logger, get_path


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    in_dir = get_path(cfg, "stage_4_dir")
    out_dir = get_path(cfg, "stage_5_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    audio_path = in_dir / "full_audio_final.mp3"
    if not audio_path.exists():
        raise FileNotFoundError(f"{audio_path} not found; run stage 4 first")

    align_cfg = cfg["stage_5_alignment"]

    from faster_whisper import WhisperModel  # imported lazily: heavy + optional at import time

    logger.info("stage_5: loading faster-whisper model '%s'", align_cfg["model_size"])
    model = WhisperModel(
        align_cfg["model_size"],
        device=align_cfg.get("device", "cpu"),
        compute_type=align_cfg.get("compute_type", "int8"),
    )

    segments, info = model.transcribe(
        str(audio_path),
        language=align_cfg.get("language", "de"),
        word_timestamps=True,
    )

    words: list[dict[str, Any]] = []
    for segment in segments:
        for word in segment.words or []:
            words.append(
                {
                    "word": word.word.strip(),
                    "start": round(word.start, 3),
                    "end": round(word.end, 3),
                }
            )

    out_path = out_dir / "word_timestamps.json"
    out_path.write_text(json.dumps(words, ensure_ascii=False, indent=2), encoding="utf-8")

    total_duration = words[-1]["end"] if words else 0.0
    logger.info(
        "stage_5: aligned %d words over %.1fs (detected language=%s, prob=%.2f)",
        len(words), total_duration, info.language, info.language_probability,
    )

    return {"word_count": len(words), "duration_sec": total_duration}
