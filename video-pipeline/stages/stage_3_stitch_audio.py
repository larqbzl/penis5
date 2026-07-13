"""Stage 3 — stitch all chunk audio files into one continuous track.

Pure logic: concatenates stage_2 mp3s in chunk order with a small silence
gap between them (local ffmpeg only, no external API).

For the common case of a single audio file (produced when stage 1 outputs one
chunk), the file is copied 1:1 via ffmpeg -c:a copy with zero re-encoding and
zero quality loss.  For multiple files the audio is concatenated at the highest
quality export settings.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from pydub import AudioSegment

from stages.utils import get_logger, get_path


def _ffmpeg_copy(src: Path, dst: Path) -> None:
    """Stream-copy a single audio file without re-encoding."""
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-c:a", "copy", str(dst)],
        check=True, capture_output=True, text=True,
    )


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    in_dir = get_path(cfg, "stage_2_dir")
    out_dir = get_path(cfg, "stage_3_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    audio_files = sorted(in_dir.glob("chunk_*.mp3"))
    if not audio_files:
        raise FileNotFoundError(f"No audio chunks found in {in_dir}; run stage 2 first")

    out_path = out_dir / "full_audio_raw.mp3"

    if len(audio_files) == 1:
        # Single chunk (the common case when stage 1 sends all text to Voicer as one request).
        # Copy without re-encoding so no quality is lost.
        _ffmpeg_copy(audio_files[0], out_path)
        duration_sec = len(AudioSegment.from_file(out_path)) / 1000
        logger.info("stage_3: single chunk — stream-copied %s (%.1fs, no re-encode)", out_path.name, duration_sec)
        return {"chunk_count": 1, "total_duration_sec": duration_sec}

    # Multiple chunks: concatenate with gap, export at high quality (320 kbps).
    gap_ms = int(cfg["stage_3_stitch"]["gap_ms"])
    gap = AudioSegment.silent(duration=gap_ms)

    stitched = AudioSegment.empty()
    for i, path in enumerate(audio_files):
        segment = AudioSegment.from_file(path)
        stitched += segment
        if i < len(audio_files) - 1:
            stitched += gap
        logger.info("stage_3: appended %s (%.1fs)", path.name, len(segment) / 1000)

    # Export at 320 kbps to minimise quality loss from the unavoidable lossy-to-lossy transcode.
    stitched.export(out_path, format="mp3", bitrate="320k")
    logger.info("stage_3: wrote %s (%.1fs total, 320 kbps)", out_path.name, len(stitched) / 1000)

    return {"chunk_count": len(audio_files), "total_duration_sec": len(stitched) / 1000}
