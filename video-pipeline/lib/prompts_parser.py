"""Parser for user-supplied numbered image-prompt documents (stage 7 input).

Accepted format (one prompt per line, arbitrary batch size — 10 or 350):
    1. Prompt text for the first scene...
    2. Prompt text for the second scene...

Also tolerates "1)" and a bare "1 " prefix, blank lines between entries, and
multi-line prompts (continuation lines with no leading "N." are appended to
the previous prompt until the next numbered line starts).
"""
from __future__ import annotations

import re

_NUMBERED_LINE_RE = re.compile(r"^\s*(\d+)[.)]\s*(.*)$")


def parse_numbered_prompts(text: str) -> list[dict[str, object]]:
    """Return an ordered list of {"index": int, "prompt_text": str}.

    - Lines are matched by their own leading number (1., 1), etc.), not by
      position, so out-of-order or gapped numbering in the source file is
      preserved and reported as-is (the caller decides whether to complain).
    - Continuation lines (no leading number) are appended to the previous
      prompt's text.
    - Blank lines are ignored.
    """
    entries: list[dict[str, object]] = []
    current: dict[str, object] | None = None

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        m = _NUMBERED_LINE_RE.match(line)
        if m:
            if current is not None:
                entries.append(current)
            current = {"index": int(m.group(1)), "prompt_text": m.group(2).strip()}
        else:
            if current is None:
                # No numbering at all yet — treat as prompt #1 implicitly.
                current = {"index": 1, "prompt_text": line.strip()}
            else:
                current["prompt_text"] = (str(current["prompt_text"]) + " " + line.strip()).strip()

    if current is not None:
        entries.append(current)

    # Drop entries with empty prompt text (e.g. a stray numbered blank line).
    entries = [e for e in entries if e["prompt_text"]]
    entries.sort(key=lambda e: e["index"])
    return entries
