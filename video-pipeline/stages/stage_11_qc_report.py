"""Stage 11 — quality-control report.

Pure logic, no external API. Summarizes: final video dimensions + duration,
image fallback/placeholder counts, and errors/warnings from the log, then
writes a short human-readable report.
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from stages.utils import ensure_dir, get_logger, get_path

_LOG_LINE_RE = re.compile(r"^(?P<ts>\S+ \S+) \| (?P<level>\S+)\s*\| stage_(?P<stage>\d+):", re.MULTILINE)


def _ffprobe_video(video_path) -> dict[str, Any]:
    """Return {duration_sec, width, height, audio_channels, audio_sample_rate} via ffprobe."""
    info: dict[str, Any] = {}
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-show_entries", "format=duration",
                "-of", "json",
                str(video_path),
            ],
            capture_output=True, text=True, check=True,
        )
        data = json.loads(result.stdout)
        fmt = data.get("format", {})
        streams = data.get("streams", [{}])
        info["duration_sec"] = float(fmt.get("duration", 0)) or None
        info["width"]  = int(streams[0].get("width", 0))  if streams else 0
        info["height"] = int(streams[0].get("height", 0)) if streams else 0
    except Exception:
        pass

    # Audio stream info
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=channels,sample_rate",
                "-of", "json",
                str(video_path),
            ],
            capture_output=True, text=True, check=True,
        )
        data = json.loads(result.stdout)
        streams = data.get("streams", [{}])
        if streams:
            info["audio_channels"]    = int(streams[0].get("channels", 0))
            info["audio_sample_rate"] = int(streams[0].get("sample_rate", 0))
    except Exception:
        pass

    return info


def _aspect_ratio_str(w: int, h: int) -> str:
    from math import gcd
    if w == 0 or h == 0:
        return "unknown"
    d = gcd(w, h)
    return f"{w // d}:{h // d}"


def collect_errors_from_log(log_path) -> list[str]:
    if not log_path.exists():
        return []
    errors = []
    for line in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if " | ERROR" in line or " | WARNING" in line:
            errors.append(line.strip())
    return errors


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    output_dir = get_path(cfg, "output_dir")
    images_dir = get_path(cfg, "stage_7_dir")
    logs_dir   = get_path(cfg, "logs_dir")

    export_cfg = cfg["stage_10_export"]
    qc_cfg     = cfg["stage_11_qc"]

    final_video_path = output_dir / export_cfg["video_filename"]
    probe = _ffprobe_video(final_video_path) if final_video_path.exists() else {}

    duration_sec = probe.get("duration_sec")
    width        = probe.get("width", 0)
    height       = probe.get("height", 0)
    ar_str       = _aspect_ratio_str(width, height)
    audio_ch     = probe.get("audio_channels", 0)
    audio_sr     = probe.get("audio_sample_rate", 0)

    retried_count     = 0
    placeholder_count = 0
    metadata_path = images_dir / "images_metadata.json"
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        retried_count     = sum(1 for m in metadata if m.get("retries", 0) > 0)
        placeholder_count = sum(1 for m in metadata if m.get("used_placeholder"))

    log_entries = collect_errors_from_log(logs_dir / "pipeline.log")

    lines = [
        "PIPELINE QC REPORT",
        "===================",
        f"Final video : {final_video_path if final_video_path.exists() else '(missing)'}",
        f"Duration    : {f'{duration_sec:.1f}s' if duration_sec else 'unknown'}",
        f"Resolution  : {width}x{height} (aspect {ar_str})" if width else "Resolution  : unknown",
        f"Audio       : {audio_ch}ch @ {audio_sr} Hz" if audio_ch else "Audio       : unknown",
        f"Images retried          : {retried_count}",
        f"Images used placeholder : {placeholder_count}",
        "",
        "Warnings / errors logged during the run:",
    ]
    if log_entries:
        lines.extend(f"  - {entry}" for entry in log_entries)
    else:
        lines.append("  (none)")

    report = "\n".join(lines)
    report_path = ensure_dir(output_dir) / qc_cfg["report_filename"]
    report_path.write_text(report, encoding="utf-8")
    logger.info("stage_11: wrote QC report to %s", report_path.name)

    return {
        "report_path"      : str(report_path),
        "duration_sec"     : duration_sec,
        "width"            : width,
        "height"           : height,
        "aspect_ratio"     : ar_str,
        "audio_channels"   : audio_ch,
        "audio_sample_rate": audio_sr,
        "retried_count"    : retried_count,
        "placeholder_count": placeholder_count,
        "log_entries_count": len(log_entries),
    }
