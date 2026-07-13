"""Stage 4 — trim/compress long silences in the stitched audio.

Local audio processing only (pydub). Detects silences longer than
`min_silence_len_ms` below `silence_thresh_db` and compresses them down to
`max_pause_ms`, while preserving a natural `speech_pad_ms` buffer on both
sides of each detected silence so word tails and onsets are never clipped.

Quality: the compressed output is exported at 320 kbps to minimise
lossy-to-lossy re-encoding degradation.
"""
from __future__ import annotations

from typing import Any

from pydub import AudioSegment
from pydub.silence import detect_silence

from stages.utils import get_logger, get_path


def compress_pauses(
    audio: AudioSegment,
    silences: list[tuple[int, int]],
    max_pause_ms: int,
    speech_pad_ms: int,
) -> AudioSegment:
    """Compress long silences while keeping a natural pad on both edges.

    For each detected silence [start, end]:
      - Keep audio[cursor : start + pad] untouched  (includes word tail)
      - Replace  [start + pad : end - pad]  with a compressed pause
        of at most max_pause_ms duration
      - Resume from (end - pad)                      (preserves word onset)

    If the compressible middle is shorter than 1 ms (silence too short or
    pad too large), the segment is kept as-is to avoid artifacts.
    """
    if not silences:
        return audio

    result = AudioSegment.empty()
    cursor = 0

    for start, end in silences:
        c_start = max(cursor, start + speech_pad_ms)   # never go before cursor
        c_end   = end - speech_pad_ms

        if c_start >= c_end:
            # Silence too short — keep as-is (natural sound preserved)
            result += audio[cursor:end]
            cursor = end
            continue

        # Keep speech + natural silence head up to c_start
        result += audio[cursor:c_start]

        # Compressed pause: at most max_pause_ms, at most the actual compressible span
        compressible_ms = c_end - c_start
        result += AudioSegment.silent(duration=min(compressible_ms, max_pause_ms))

        cursor = c_end   # resumes speech_pad_ms before end → word onset preserved

    result += audio[cursor:]
    return result


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    in_dir  = get_path(cfg, "stage_3_dir")
    out_dir = get_path(cfg, "stage_4_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    in_path = in_dir / "full_audio_raw.mp3"
    if not in_path.exists():
        raise FileNotFoundError(f"{in_path} not found; run stage 3 first")

    trim_cfg = cfg["stage_4_trim"]
    audio = AudioSegment.from_file(in_path)

    silences = detect_silence(
        audio,
        min_silence_len=int(trim_cfg["min_silence_len_ms"]),
        silence_thresh=int(trim_cfg["silence_thresh_db"]),
    )
    trimmed = compress_pauses(
        audio,
        silences,
        max_pause_ms=int(trim_cfg["max_pause_ms"]),
        speech_pad_ms=int(trim_cfg["speech_pad_ms"]),
    )

    out_path = out_dir / "full_audio_final.mp3"
    # Export at 320 kbps to keep quality as close to the input as possible.
    trimmed.export(out_path, format="mp3", bitrate="320k")

    logger.info(
        "stage_4: compressed %d pause(s); %.1fs -> %.1fs (pad=%dms)",
        len(silences), len(audio) / 1000, len(trimmed) / 1000,
        int(trim_cfg["speech_pad_ms"]),
    )

    return {
        "pauses_compressed": len(silences),
        "original_duration_sec": len(audio) / 1000,
        "final_duration_sec": len(trimmed) / 1000,
    }
