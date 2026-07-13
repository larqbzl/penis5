"""Reads the style-reference image URLs uploaded via the webapp's
"Референсы стиля" section (stored with a permanent public URL in object
storage, written by the Express server to this JSON file).

Between 1 and 3 of the slots may be filled — only the slots that actually
have an uploaded file are sent to Atlas Cloud; empty slots are omitted
entirely (never sent as null/empty entries in `images`).

File: video-pipeline/webapp/references.json
    {
      "master_scene": {"url": "https://.../api/storage/objects/...", ...},
      "character":    {"url": "...", ...},
      "typography":   {"url": "...", ...}
    }
Any subset of these keys may be present.

Order matters for whichever slots are present: Atlas Cloud's `images`
field is a positional list built by walking [master_scene, character,
typography] and keeping only the slots that have a URL.
"""
from __future__ import annotations

import json
from pathlib import Path

REFERENCE_SLOTS = ["master_scene", "character", "typography"]

_REFERENCES_FILE = Path(__file__).resolve().parent.parent / "webapp" / "references.json"


def load_reference_urls() -> list[str]:
    """Return the uploaded reference URLs (1 to 3) in fixed slot order.

    Only slots that actually have an uploaded file are included. Raises if
    none at all have been uploaded yet.
    """
    if not _REFERENCES_FILE.exists():
        raise RuntimeError(
            "Референсы стиля не загружены. Загрузите хотя бы 1 картинку "
            "(мастер-сцена, персонаж и/или типографика/иконки) в разделе "
            "«Референсы стиля» веб-интерфейса перед генерацией."
        )
    try:
        data = json.loads(_REFERENCES_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Не удалось прочитать references.json: {exc}") from exc

    urls = [data[slot]["url"] for slot in REFERENCE_SLOTS if (data.get(slot) or {}).get("url")]
    if not urls:
        raise RuntimeError(
            "Не загружено ни одного референса. Загрузите хотя бы 1 картинку "
            "в разделе «Референсы стиля»."
        )
    return urls
