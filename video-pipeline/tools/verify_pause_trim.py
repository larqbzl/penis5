"""Verification script: measures dB just before/after each detected silence
boundary on raw (stage 3) vs trimmed (stage 4) audio, to check whether
stage 4 clips live speech instead of cutting on real silence.

Usage: python tools/verify_pause_trim.py
Run from the video-pipeline/ directory.
"""
from __future__ import annotations
import sys
import yaml
from pathlib import Path
from pydub import AudioSegment
from pydub.silence import detect_silence

ROOT = Path(__file__).resolve().parent.parent
cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
trim_cfg = cfg["stage_4_trim"]

RAW_PATH = ROOT / "stage_3_audio_stitched" / "full_audio_raw.mp3"
TRIMMED_PATH = ROOT / "stage_4_audio_trimmed" / "full_audio_final.mp3"

WINDOW_MS = 150

def dbfs_window(audio: AudioSegment, center_ms: int, before: bool) -> float:
    """dBFS of a WINDOW_MS slice immediately before or after center_ms."""
    if before:
        seg = audio[max(0, center_ms - WINDOW_MS):center_ms]
    else:
        seg = audio[center_ms:center_ms + WINDOW_MS]
    if len(seg) == 0:
        return float("-inf")
    return seg.dBFS if seg.dBFS == seg.dBFS else float("-inf")  # nan guard

def analyze(label: str, audio: AudioSegment) -> list[tuple[int, int, float, float]]:
    silences = detect_silence(
        audio,
        min_silence_len=int(trim_cfg["min_silence_len_ms"]),
        silence_thresh=int(trim_cfg["silence_thresh_db"]),
    )
    rows = []
    print(f"\n=== {label}: duration={len(audio)/1000:.3f}s, silences found: {len(silences)} ===")
    print(f"{'#':<3}{'start_ms':<10}{'end_ms':<10}{'len_ms':<10}{'dB_before':<12}{'dB_after':<12}")
    for i, (start, end) in enumerate(silences):
        db_before = dbfs_window(audio, start, before=True)
        db_after = dbfs_window(audio, end, before=False)
        print(f"{i:<3}{start:<10}{end:<10}{end-start:<10}{db_before:<12.1f}{db_after:<12.1f}")
        rows.append((start, end, db_before, db_after))
    return rows

if not RAW_PATH.exists():
    sys.exit(f"missing {RAW_PATH}")
if not TRIMMED_PATH.exists():
    sys.exit(f"missing {TRIMMED_PATH}")

raw = AudioSegment.from_file(RAW_PATH)
trimmed = AudioSegment.from_file(TRIMMED_PATH)

print(f"stage_4_trim config: silence_thresh_db={trim_cfg['silence_thresh_db']}, "
      f"min_silence_len_ms={trim_cfg['min_silence_len_ms']}, "
      f"max_pause_ms={trim_cfg['max_pause_ms']}, speech_pad_ms={trim_cfg['speech_pad_ms']}")

raw_rows = analyze("RAW (stage 3, pre-trim)", raw)
trimmed_rows = analyze("TRIMMED (stage 4, post-trim)", trimmed)

# Extra check: dB right before each trimmed-audio silence boundary, using a
# smaller window matched to speech_pad_ms, to see if we're cutting into live speech.
pad = int(trim_cfg["speech_pad_ms"])
print(f"\n=== Cut-point check on TRIMMED audio (window={pad}ms before each silence start) ===")
print(f"{'#':<3}{'start_ms':<10}{'dB_justBefore':<16}{'verdict'}")
silences_trimmed = detect_silence(
    trimmed,
    min_silence_len=int(trim_cfg["min_silence_len_ms"]),
    silence_thresh=int(trim_cfg["silence_thresh_db"]),
)
for i, (start, end) in enumerate(silences_trimmed):
    seg = trimmed[max(0, start - pad):start]
    db = seg.dBFS if len(seg) > 0 and seg.dBFS == seg.dBFS else float("-inf")
    verdict = "OK (real silence)" if db < -35 else "BUG: cutting live speech"
    print(f"{i:<3}{start:<10}{db:<16.1f}{verdict}")
