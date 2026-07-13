"""Stage 6 — build image prompts tied to positions in the text.

Pure logic, no external API. Uses the word-level timestamps from stage 5 to
split the narration into evenly-timed segments, and turns each segment's
text into a short image prompt.

The number of segments (slides/images) is computed dynamically from the
script length, not fixed:
    estimated_speech_seconds = total_chars / chars_per_second   (default 15.5)
    image_count              = round(estimated_speech_seconds / seconds_per_slide)  (default 2.6)
`stage_6_prompts.max_image_count` in config.yaml is only an upper safety cap
for unusually long scripts — not the default count.
"""
from __future__ import annotations

import json
from typing import Any

from pydub import AudioSegment

from stages.utils import get_logger, get_path, split_into_sentences


def compute_target_image_count(
    script_text: str, chars_per_second: float, seconds_per_slide: float, max_cap: int
) -> tuple[int, float]:
    """Return (image_count, estimated_speech_seconds) from the script text length.

    Always returns at least 1 image, even for a near-empty script, and never
    exceeds `max_cap` (a safety limit for unusually long scripts).
    """
    total_chars = len(script_text.strip())
    if total_chars <= 0 or chars_per_second <= 0 or seconds_per_slide <= 0:
        return 1, 0.0

    estimated_seconds = total_chars / chars_per_second
    raw_count = estimated_seconds / seconds_per_slide
    count = max(1, round(raw_count))
    count = min(count, max(1, int(max_cap)))
    return count, estimated_seconds


def build_segments_from_script_text(
    script_text: str, total_duration: float, target_count: int, min_seconds: float
) -> list[dict[str, Any]]:
    """Fallback segmentation used when stage 5 produced no words.

    This happens when stage 2 ran in fallback (placeholder) TTS mode, so
    there is no real speech for faster-whisper to transcribe. To keep the
    full pipeline runnable end-to-end for free, split the original script
    text evenly across the known audio duration instead of word timestamps.
    """
    sentences = split_into_sentences(script_text)
    if not sentences or total_duration <= 0:
        return []

    segment_count = max(1, min(target_count, len(sentences)))
    seg_duration = max(total_duration / segment_count, min_seconds)

    # Distribute sentences evenly (by count) across `segment_count` buckets.
    buckets: list[list[str]] = [[] for _ in range(segment_count)]
    for i, sentence in enumerate(sentences):
        buckets[i * segment_count // len(sentences)].append(sentence)

    segments = []
    cursor = 0.0
    for bucket in buckets:
        if not bucket:
            continue
        start = cursor
        end = min(cursor + seg_duration, total_duration)
        segments.append({"start": start, "end": end, "text": " ".join(bucket)})
        cursor = end

    return segments


def group_words_into_segments(
    words: list[dict[str, Any]], target_count: int, min_seconds: float
) -> list[dict[str, Any]]:
    if not words:
        return []

    total_duration = words[-1]["end"]
    ideal_len = max(total_duration / max(target_count, 1), min_seconds)

    segments: list[dict[str, Any]] = []
    current_words: list[str] = []
    seg_start = words[0]["start"]

    for word in words:
        current_words.append(word["word"])
        if word["end"] - seg_start >= ideal_len:
            segments.append(
                {"start": seg_start, "end": word["end"], "text": " ".join(current_words)}
            )
            current_words = []
            seg_start = word["end"]

    if current_words:
        segments.append(
            {"start": seg_start, "end": words[-1]["end"], "text": " ".join(current_words)}
        )

    return segments


def build_prompt(text: str, style_suffix: str) -> str:
    snippet = text.strip()
    if len(snippet) > 220:
        snippet = snippet[:220].rsplit(" ", 1)[0] + "..."
    return f"{snippet}{style_suffix}"


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    in_dir = get_path(cfg, "stage_5_dir")
    out_dir = get_path(cfg, "stage_6_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    words_path = in_dir / "word_timestamps.json"
    if not words_path.exists():
        raise FileNotFoundError(f"{words_path} not found; run stage 5 first")

    prompt_cfg = cfg["stage_6_prompts"]
    words = json.loads(words_path.read_text(encoding="utf-8"))

    script_path = get_path(cfg, "input_script")
    script_text = script_path.read_text(encoding="utf-8") if script_path.exists() else ""

    target_count, estimated_seconds = compute_target_image_count(
        script_text,
        chars_per_second=float(prompt_cfg["chars_per_second"]),
        seconds_per_slide=float(prompt_cfg["seconds_per_slide"]),
        max_cap=int(prompt_cfg["max_image_count"]),
    )
    logger.info(
        "stage_6: script is %d chars -> estimated %.1fs speech -> target %d image(s) "
        "(chars_per_second=%.2f, seconds_per_slide=%.2f, cap=%d)",
        len(script_text.strip()), estimated_seconds, target_count,
        prompt_cfg["chars_per_second"], prompt_cfg["seconds_per_slide"], prompt_cfg["max_image_count"],
    )

    used_text_fallback = False
    segments = group_words_into_segments(
        words,
        target_count=target_count,
        min_seconds=float(prompt_cfg["min_seconds_per_image"]),
    )

    if not segments:
        # No usable word timestamps (e.g. stage 2 ran in placeholder/fallback
        # TTS mode, so there was no real speech for whisper to align). Fall
        # back to segmenting the original script text across the audio's
        # known duration so the pipeline can still be exercised end-to-end.
        used_text_fallback = True
        audio_path = get_path(cfg, "stage_4_dir") / "full_audio_final.mp3"
        total_duration = len(AudioSegment.from_file(audio_path)) / 1000 if audio_path.exists() else 0.0
        logger.warning(
            "stage_6: no word timestamps from stage 5 — falling back to "
            "script-text segmentation over %.1fs of audio", total_duration,
        )
        segments = build_segments_from_script_text(
            script_text,
            total_duration,
            target_count=target_count,
            min_seconds=float(prompt_cfg["min_seconds_per_image"]),
        )

    prompts = []
    for idx, seg in enumerate(segments, start=1):
        prompts.append(
            {
                "index": idx,
                "image_file": f"{idx:03d}.png",
                "start": round(seg["start"], 3),
                "end": round(seg["end"], 3),
                "text_context": seg["text"],
                "prompt": build_prompt(seg["text"], prompt_cfg["style_suffix"]),
            }
        )

    out_path = out_dir / "prompts.json"
    out_path.write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")

    logger.info(
        "stage_6: built %d image prompts (target %d, used_text_fallback=%s)",
        len(prompts), target_count, used_text_fallback,
    )

    return {
        "prompt_count": len(prompts),
        "target_image_count": target_count,
        "estimated_speech_seconds": round(estimated_seconds, 2),
        "used_text_fallback": used_text_fallback,
    }
