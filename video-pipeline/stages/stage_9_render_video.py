"""Stage 9 — render the draft video with ffmpeg.

Calls ffmpeg via subprocess. Each image is:
  1. Scaled to fit inside output_width × output_height (preserving aspect ratio)
  2. Padded with black bars to exactly output_width × output_height
  3. A randomised Ken Burns effect (zoom/pan) is applied
Output resolution is always output_width × output_height (default 1920×1080)
regardless of the source image dimensions.

Audio is muxed at high quality: AAC 192 kbps, 48 kHz stereo.

Effect types per image (deterministic seed from filename, reproducible across runs):
  zoom_in / zoom_out / pan_lr / pan_rl / pan_ud / pan_du / combo
Anti-repeat: if the previous 2 slides share the same type the next is forced different.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
from pathlib import Path
from typing import Any

from stages.utils import ensure_dir, get_logger, get_path

# ---------------------------------------------------------------------------
# Effect selection
# ---------------------------------------------------------------------------

_EFFECT_TYPES   = ["zoom_in", "zoom_out", "pan_lr", "pan_rl", "pan_ud", "pan_du", "combo"]
_EFFECT_WEIGHTS = [20, 20, 14, 14, 11, 11, 10]


def _choose_effect(image_name: str, forbidden: str | None) -> str:
    rng = random.Random(hash(image_name) & 0xFFFFFFFF)
    types, weights = _EFFECT_TYPES, _EFFECT_WEIGHTS
    if forbidden is not None:
        pairs = [(t, w) for t, w in zip(types, weights) if t != forbidden]
        types, weights = zip(*pairs)  # type: ignore[assignment]
    return rng.choices(list(types), weights=list(weights), k=1)[0]


def _pick_effect(image_name: str, recent: list[str]) -> str:
    forbidden = None
    if len(recent) >= 2 and recent[-1] == recent[-2]:
        forbidden = recent[-1]
    return _choose_effect(image_name, forbidden)


# ---------------------------------------------------------------------------
# zoompan filter builder — output is always output_w × output_h
# ---------------------------------------------------------------------------

def _build_filter(
    image_name: str,
    effect: str,
    duration: float,
    fps: int,
    output_w: int,
    output_h: int,
) -> str:
    """Return a complete ffmpeg -vf filter string for one image clip.

    Pipeline:
      scale+pad  → fit image into output_w×output_h with black letterbox/pillarbox
      ×8 upscale → feed a high-resolution canvas to zoompan for smooth movement
      zoompan    → Ken Burns effect, outputs exactly output_w×output_h
      setsar     → signal square pixels
    """
    frames = max(int(round(duration * fps)), 1)
    rng = random.Random(hash(image_name) & 0xFFFFFFFF)

    # High-res canvas size (same 16:9 ratio, × 4 scale for smooth zoompan)
    canvas_w = output_w * 4   # 7680 for 1080p
    canvas_h = output_h * 4   # 4320 for 1080p

    # Step 1: fit image into canvas with black padding (handles any aspect ratio)
    fit_filter = (
        f"scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=decrease,"
        f"pad={canvas_w}:{canvas_h}:(ow-iw)/2:(oh-ih)/2"
    )

    # Step 2: zoompan expressions
    if effect == "zoom_in":
        z_end  = rng.uniform(1.05, 1.15)
        z_expr = f"1+({z_end:.4f}-1)*on/{frames}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    elif effect == "zoom_out":
        z_start = rng.uniform(1.05, 1.15)
        z_expr  = f"{z_start:.4f}+(1.0000-{z_start:.4f})*on/{frames}"
        x_expr  = "iw/2-(iw/zoom/2)"
        y_expr  = "ih/2-(ih/zoom/2)"

    elif effect == "pan_lr":
        z_val  = rng.uniform(1.02, 1.05)
        z_expr = f"{z_val:.4f}"
        x_expr = f"(iw-iw/zoom)*on/{frames}"
        y_expr = "ih/2-(ih/zoom/2)"

    elif effect == "pan_rl":
        z_val  = rng.uniform(1.02, 1.05)
        z_expr = f"{z_val:.4f}"
        x_expr = f"(iw-iw/zoom)*(1-on/{frames})"
        y_expr = "ih/2-(ih/zoom/2)"

    elif effect == "pan_ud":
        z_val  = rng.uniform(1.02, 1.05)
        z_expr = f"{z_val:.4f}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*on/{frames}"

    elif effect == "pan_du":
        z_val  = rng.uniform(1.02, 1.05)
        z_expr = f"{z_val:.4f}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(1-on/{frames})"

    elif effect == "combo":
        z_start = 1.02
        z_end   = rng.uniform(1.05, 1.10)
        z_expr  = f"{z_start:.4f}+({z_end:.4f}-{z_start:.4f})*on/{frames}"
        x_dir   = rng.choice(["lr", "rl"])
        y_dir   = rng.choice(["ud", "du"])
        x_expr  = f"(iw-iw/zoom)*on/{frames}"   if x_dir == "lr" else f"(iw-iw/zoom)*(1-on/{frames})"
        y_expr  = f"(ih-ih/zoom)*on/{frames}"   if y_dir == "ud" else f"(ih-ih/zoom)*(1-on/{frames})"

    else:
        z_expr = "1+0.05*on/{frames}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    zoompan = (
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}'"
        f":d={frames}:s={output_w}x{output_h}:fps={fps}"
    )

    return f"{fit_filter},{zoompan},setsar=1"


# ---------------------------------------------------------------------------
# ffmpeg helpers
# ---------------------------------------------------------------------------

def _run_ffmpeg(cmd: list[str], logger, label: str) -> None:
    """Run an ffmpeg command, logging the full command line before executing."""
    logger.info("stage_9 ffmpeg [%s]: %s", label, " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error("stage_9 ffmpeg [%s] stderr: %s", label, result.stderr[-2000:])
        raise subprocess.CalledProcessError(result.returncode, cmd, result.stdout, result.stderr)


def render_image_clip(
    image_path: Path,
    duration: float,
    out_path: Path,
    video_cfg: dict[str, Any],
    effect: str,
    logger,
) -> None:
    """Renders to a .tmp file first, then atomically renames into place — so a
    crash mid-render never leaves a truncated file at `out_path` that a later
    resumed run would mistake for a valid, already-rendered clip."""
    fps      = int(video_cfg["fps"])
    out_w    = int(video_cfg["output_width"])
    out_h    = int(video_cfg["output_height"])
    vf = _build_filter(image_path.name, effect, duration, fps, out_w, out_h)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", str(image_path),
        "-vf", vf, "-t", str(duration),
        "-c:v", "libx264", "-preset", video_cfg["preset"], "-crf", str(video_cfg["crf"]),
        "-pix_fmt", "yuv420p", str(tmp_path),
    ]
    _run_ffmpeg(cmd, logger, f"clip:{image_path.name}")
    os.replace(tmp_path, out_path)


def concat_clips(clip_paths: list[Path], concat_list_path: Path, out_path: Path, logger) -> None:
    concat_list_path.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in clip_paths), encoding="utf-8"
    )
    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list_path),
        "-c", "copy", str(out_path),
    ]
    _run_ffmpeg(cmd, logger, "concat")


def get_audio_duration(path: Path) -> float:
    """Return audio duration in seconds via ffprobe."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=duration", "-of", "default=noprint_wrappers=1:nokey=1",
         str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


def mux_audio(video_path: Path, audio_path: Path, out_path: Path, logger) -> None:
    """Mux video + audio; encode audio at 192 kbps AAC, 48 kHz stereo.

    No -shortest: the audio is the authoritative duration.  The video was
    already extended (via the last clip's duration) to be >= audio length,
    so both streams end at roughly the same time without clipping either.
    """
    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-i", str(audio_path),
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        str(out_path),
    ]
    _run_ffmpeg(cmd, logger, "mux_audio")


# ---------------------------------------------------------------------------
# Stage entry point
# ---------------------------------------------------------------------------

def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger       = get_logger(cfg)
    timeline_dir = get_path(cfg, "stage_8_dir")
    images_dir   = get_path(cfg, "stage_7_dir")
    audio_dir    = get_path(cfg, "stage_4_dir")
    out_dir      = ensure_dir(get_path(cfg, "stage_9_dir"))

    timeline_path = timeline_dir / "timeline.json"
    if not timeline_path.exists():
        raise FileNotFoundError(f"{timeline_path} not found; run stage 8 first")
    audio_path = audio_dir / "full_audio_final.mp3"
    if not audio_path.exists():
        raise FileNotFoundError(f"{audio_path} not found; run stage 4 first")

    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    if not timeline:
        raise ValueError("timeline.json is empty; nothing to render")

    # Audio is the authoritative duration.  If the whisper timeline ends before
    # the audio ends, we extend the last image clip to cover the remainder so
    # the mux step never needs -shortest and never clips the audio tail.
    audio_duration = get_audio_duration(audio_path)
    timeline_duration = max(e["end"] for e in timeline)
    tail_extension = max(0.0, audio_duration - timeline_duration)
    if tail_extension > 0:
        logger.info(
            "stage_9: audio (%.3fs) > timeline (%.3fs); extending last clip by +%.3fs",
            audio_duration, timeline_duration, tail_extension,
        )

    video_cfg  = cfg["stage_9_video"]
    clips_dir  = ensure_dir(out_dir / "_clips")

    recent_effects: list[str] = []
    clip_paths: list[Path] = []
    skipped_count = 0

    for idx, entry in enumerate(timeline):
        image_path = images_dir / entry["image"]
        duration   = max(entry["end"] - entry["start"], 0.1)
        # Extend the last clip so video >= audio length
        if idx == len(timeline) - 1 and tail_extension > 0:
            duration += tail_extension
        clip_path  = clips_dir / f"{Path(entry['image']).stem}.mp4"

        # Effect choice is deterministic from the image name, so we recompute
        # it even for already-rendered (skipped) clips — this keeps the
        # anti-repeat `recent_effects` sequence identical to a from-scratch
        # run, it just avoids redoing the actual ffmpeg encode.
        effect = _pick_effect(entry["image"], recent_effects)
        recent_effects.append(effect)
        if len(recent_effects) > 3:
            recent_effects.pop(0)

        if clip_path.exists() and clip_path.stat().st_size > 0:
            skipped_count += 1
            logger.info("stage_9: клип %s уже отрендерен — пропускаем (resume)", clip_path.name)
        else:
            render_image_clip(image_path, duration, clip_path, video_cfg, effect, logger)
            logger.info("stage_9: rendered %s (%.2fs, %s)", entry["image"], duration, effect)
        clip_paths.append(clip_path)

    if skipped_count:
        logger.info(
            "stage_9: возобновление — %d/%d клипов уже были готовы, отрендерено %d новых",
            skipped_count, len(timeline), len(timeline) - skipped_count,
        )

    silent_video_path = out_dir / "draft_silent.mp4"
    concat_clips(clip_paths, clips_dir / "concat_list.txt", silent_video_path, logger)

    draft_path = out_dir / "draft.mp4"
    mux_audio(silent_video_path, audio_path, draft_path, logger)

    logger.info("stage_9: wrote %s from %d clips", draft_path.name, len(clip_paths))
    return {"clip_count": len(clip_paths), "draft_path": str(draft_path)}
