---
name: Video pipeline stage_4 pause-trim baseline
description: Verified/approved config values for video-pipeline's stage_4_trim (pause compression) — do not change without explicit user request.
---

`video-pipeline/config.yaml` → `stage_4_trim` block (`min_silence_len_ms: 150`,
`max_pause_ms: 20`, `speech_pad_ms: 60`) is a **user-approved baseline**
(confirmed by ear, not just metrics, 2026-07-11). Treat as locked config —
do not tune these three values on your own initiative.

**Why:** earlier defaults (`max_pause_ms=350`, `min_silence_len_ms=400`) left
audible ~350ms dead-air gaps between sentences and silently skipped shorter
(~200ms) gaps. The current values fix that (gaps ~135ms, no clipped words)
and were verified against a full re-render, not just simulated on a test
file.

**How to apply:** if asked to touch stage 4 pause logic again, run
`python video-pipeline/tools/verify_pause_trim.py` before and after any
change to confirm no live speech is being clipped (verdict column checks
dB just before each cut point). Full history/rationale is documented inline
in `config.yaml` right above the `stage_4_trim` block — read that first.
