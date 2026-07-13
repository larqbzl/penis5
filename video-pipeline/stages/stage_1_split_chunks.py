"""Stage 1 — split the input script into TTS-sized chunks.

Pure logic, no external API. Reads input/script.txt, writes
stage_1_tts_chunks/chunk_001.txt ... chunk_00N.txt, each <= max_chunk_chars,
split only on sentence boundaries so no sentence is ever cut in half.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from stages.utils import get_logger, get_path, split_into_sentences


def build_chunks(sentences: list[str], max_chars: int) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for sentence in sentences:
        sentence_len = len(sentence) + (1 if current else 0)  # + joining space
        if current and current_len + sentence_len > max_chars:
            chunks.append(" ".join(current))
            current = [sentence]
            current_len = len(sentence)
        else:
            current.append(sentence)
            current_len += sentence_len

        # A single sentence longer than max_chars must still be emitted on
        # its own rather than dropped or silently truncated.
        if current_len > max_chars and len(current) == 1:
            chunks.append(current[0])
            current = []
            current_len = 0

    if current:
        chunks.append(" ".join(current))

    return chunks


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    logger = get_logger(cfg)
    input_path = get_path(cfg, "input_script")
    out_dir = get_path(cfg, "stage_1_dir")
    out_dir.mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        raise FileNotFoundError(f"Input script not found: {input_path}")

    max_chars = int(cfg["stage_1_split"]["max_chunk_chars"])
    text = input_path.read_text(encoding="utf-8")
    sentences = split_into_sentences(text)
    if not sentences:
        raise ValueError("Input script is empty after sentence splitting")

    chunks = build_chunks(sentences, max_chars)

    # Clean stale chunk files from a previous run before writing fresh ones.
    for old in out_dir.glob("chunk_*.txt"):
        old.unlink()

    for idx, chunk in enumerate(chunks, start=1):
        chunk_path = out_dir / f"chunk_{idx:03d}.txt"
        chunk_path.write_text(chunk, encoding="utf-8")
        logger.info(
            "stage_1: wrote %s (%d chars, max %d)", chunk_path.name, len(chunk), max_chars
        )

    over_limit = [c for c in chunks if len(c) > max_chars]
    if over_limit:
        logger.warning(
            "stage_1: %d chunk(s) exceed max_chunk_chars because a single "
            "sentence is longer than the limit", len(over_limit)
        )

    return {"chunk_count": len(chunks), "over_limit_count": len(over_limit)}
