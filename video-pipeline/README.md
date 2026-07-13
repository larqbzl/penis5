# Video Pipeline

An 11-stage, disk-based pipeline that turns a text script into a finished
video (synced images + narration), ready to hand off to CapCut for final
edit.

Every stage is a separate function in its own file under `stages/`. Each
stage reads its input from files on disk and writes its output to files on
disk — no stage holds state in memory for another stage — so any single
stage can be re-run on its own once its input files exist.

## Stages

| # | Folder | What it does | External API |
|---|--------|---------------|---------------|
| 1 | `stage_1_tts_chunks` | Split `input/script.txt` into ≤5000-char chunks on sentence boundaries | — |
| 2 | `stage_2_audio_raw` | TTS per chunk via a Telegram bot | Telegram bot (fallback: silence-length placeholder) |
| 3 | `stage_3_audio_stitched` | Concatenate all chunk audio into one track | — |
| 4 | `stage_4_audio_trimmed` | Trim/compress long pauses → **final audio** | — |
| 5 | `stage_5_alignment` | Word-level timestamps via faster-whisper (local model) | — |
| 6 | `stage_6_image_prompts` | Build ~400 image prompts tied to text position | — |
| 7 | `stage_7_images_raw` | Generate one image per prompt via Atlas Cloud, with per-image retry and 3 fixed style references | Atlas Cloud (no fallback — requires `ATLAS_CLOUD_API_KEY`) |
| 8 | `stage_8_timeline` | Build `timeline.json` mapping images to start/end times | — |
| 9 | `stage_9_video_draft` | Render `draft.mp4` with ffmpeg + Ken Burns zoom/pan | — |
| 10 | `output/final_for_capcut` | Copy final video + write `.srt` subtitles for CapCut import | — |
| 11 | `output/final_for_capcut/qc_report.txt` | QC report: duration, retries, errors | — |

Stages 1, 3, 6, 8, and 11 are pure Python logic — no external service,
always fully functional. Stage 2 calls a paid external service and falls
back automatically to a free placeholder when no API key is set in
`config.yaml`. Stage 7 calls Atlas Cloud (real money per image) and does
**not** fall back to a placeholder — it raises a clear error if
`ATLAS_CLOUD_API_KEY` is missing, since silently producing placeholder
images at this stage would be more confusing than an explicit failure.

## Usage

```bash
# run everything from stage 1 to 11
python run.py --all

# resume a full run starting partway through
python run.py --all --from 5

# run a single stage (re-runs just that stage's output)
python run.py --stage 4

# use a different config file
python run.py --config other_config.yaml --stage 1
```

All settings and API keys live in `config.yaml` — nothing is hardcoded in
the stage files.

## Enabling real TTS / real image generation

- **Stage 2 (TTS):** set `stage_2_tts.bot_token` and `stage_2_tts.chat_id`
  in `config.yaml`. The stage sends each chunk's text to the bot via the
  Telegram Bot API and waits for a voice/audio reply in the same chat.
  Adjust `synthesize_via_telegram_bot()` in `stages/stage_2_tts.py` if your
  bot's actual reply protocol differs.
- **Stage 7 (images):** set the `ATLAS_CLOUD_API_KEY` secret (via the
  webapp's "API Keys" tab, or as a Replit secret / `.local_secrets.json`
  entry). Unlike stage 2, there is no free fallback for stage 7 — leaving
  the key unset makes the stage fail loudly instead of generating
  placeholders.

## Stage 7 — Atlas Cloud image generation

Stage 7 is decoupled from stage 6: instead of consuming stage 6's
speech-timed `prompts.json` automatically, it takes a **user-supplied
numbered prompt document** (`1. ...`, `2. ...`, etc.), uploaded from the
webapp's "Картинки" tab or dropped at
`video-pipeline/input/image_prompts.txt`. Wiring stage 7's output back to
speech timing (stage 6 → stage 8 sync) is a separate, later stage — not
part of this change.

Key pieces:

- `lib/atlas_cloud_client.py` — async submit + poll client for Atlas Cloud,
  with exponential backoff on 429/5xx.
- `lib/prompts_parser.py` — parses the numbered prompt document into
  ordered `(index, prompt_text)` entries.
- `lib/references.py` — reads the 3 fixed style reference URLs (master
  scene, character, typography/icons) from `webapp/references.json`,
  populated by uploading images in the webapp; images are stored in
  Replit Object Storage with a permanent public URL (not Atlas Cloud's own
  `uploadMedia`, which is ephemeral).
- `lib/image_manifest.py` — tracks per-prompt status/cost in
  `stage_7_images_raw/manifest.json`, so re-running only generates prompts
  that are missing or whose text changed (resumability). Output files are
  named by prompt index (`image_0001.jpg`, …), never by completion order,
  since requests complete concurrently and out of order.
- `stages/stage_7_generate_images.py` — runs the batch with a bounded
  thread pool (`stage_7_images.max_concurrent_requests` in `config.yaml`).
- `webapp/image_gen_orchestrator.py` — background job runner for the
  webapp's start/stop controls (mirrors `webapp/orchestrator.py`'s
  lock-file pattern, but scoped to stage 7 only).

**Price-locked request fields** (`stage_7_images.atlas_request` in
`config.yaml`: model, quality, size, moderation, output_format,
`enable_sync_mode`) and `cost_per_image_usd` must not be changed without
an explicit request — they were set deliberately to match a specific
per-image price and changing them changes the bill.

**Concurrency default:** `stage_7_images.max_concurrent_requests` is
currently a conservative placeholder (`4`), not yet empirically validated
against Atlas Cloud's actual rate limits. Before running a full batch
(e.g. ~350 images), run the ramp test once a real `ATLAS_CLOUD_API_KEY` is
available:

```bash
python tools/test_atlas_rate_limit.py
```

It ramps concurrency (default 5 → 10 → 20) and writes a report to
`webapp/status/atlas_rate_limit_test.json`. Update
`max_concurrent_requests` based on the result, and record the finding
here:

> **Atlas Cloud concurrency test result:** _not yet run — pending a real
> `ATLAS_CLOUD_API_KEY`._

## Logs & QC

Every stage logs its start/end/success/error to `logs/pipeline.log`
(rotated automatically). Stage 11 reads that log plus stage 7's retry
metadata to produce `output/final_for_capcut/qc_report.txt`: final video
duration, number of images that needed a retry or placeholder, and every
warning/error raised during the run.

## Audio Pause Trimming (stage 4) — baseline config, verified

The `stage_4_trim` block in `config.yaml` controls how pauses between
sentences are shortened. Current values are a **verified baseline**
(approved by ear, not just metrics, on 2026-07-11) — do not change them
without an explicit user request:

```yaml
stage_4_trim:
  min_silence_len_ms: 150   # shortest gap that counts as a "pause" to trim
  max_pause_ms: 20          # residual pause length after compression (near-zero)
  speech_pad_ms: 60         # padding kept on each side so live speech isn't clipped
```

With these values, on a 5-sentence German test script, inter-sentence gaps
compressed to ~135ms with no clipped word endings and no choppy/stuttering
artifact, and audio duration correctly shortened (8.03s → 7.17s) with no
speech lost. Earlier defaults (`max_pause_ms=350`, `min_silence_len_ms=400`)
left audible ~350ms dead-air blocks between sentences and silently skipped
shorter (~200ms) gaps — see the comment block above `stage_4_trim` in
`config.yaml` for the full history.

Before changing any of these three values, run
`python tools/verify_pause_trim.py` from `video-pipeline/` — it's the
permanent regression check for this logic, comparing dB right before/after
every detected silence boundary on raw vs. trimmed audio to catch clipped
speech.

## Requirements

Installed automatically in this environment: Python 3.11, `ffmpeg`
(system), and the pip packages `pyyaml`, `pydub`, `faster-whisper`,
`pillow`, `requests`, `numpy` (see root `pyproject.toml`).
