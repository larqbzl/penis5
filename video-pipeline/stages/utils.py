"""Shared helpers used by every stage: config loading, paths, logging.

Every stage reads its input from disk and writes its output to disk. No
stage keeps in-memory state that another stage depends on, so any stage
can be re-run in isolation with `python run.py --stage N`.
"""
from __future__ import annotations

import logging
import logging.handlers
import re
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_LOGGER_NAME = "pipeline"
_logger_configured = False


def load_config(config_path: Path | str | None = None) -> dict[str, Any]:
    """Load config.yaml from the project root (or an explicit path)."""
    path = Path(config_path) if config_path else PROJECT_ROOT / "config.yaml"
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    return cfg


def get_path(cfg: dict[str, Any], key: str) -> Path:
    """Resolve a `paths.<key>` entry from config to an absolute Path."""
    rel = cfg["paths"][key]
    return PROJECT_ROOT / rel


def get_logger(cfg: dict[str, Any]) -> logging.Logger:
    """Return the shared pipeline logger, configured once per process."""
    global _logger_configured
    logger = logging.getLogger(_LOGGER_NAME)
    if _logger_configured:
        return logger

    logs_dir = get_path(cfg, "logs_dir")
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "pipeline.log"

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)

    _logger_configured = True
    return logger


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def split_into_sentences(text: str) -> list[str]:
    """Split text into sentences on '.', '!', '?' followed by whitespace.

    Good enough for German prose scripts; keeps punctuation attached to
    the sentence it ends, and drops empty fragments.
    """
    text = text.strip()
    if not text:
        return []
    parts = _SENTENCE_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def format_srt_timestamp(seconds: float) -> str:
    millis_total = int(round(seconds * 1000))
    hours, millis_total = divmod(millis_total, 3_600_000)
    minutes, millis_total = divmod(millis_total, 60_000)
    secs, millis = divmod(millis_total, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
