# AutoVid Pipeline

A full-stack video production pipeline that converts a text script into a finished video through 11 automated stages: TTS synthesis, audio processing, image generation, timeline building, and ffmpeg rendering.

## Stack

- **Frontend**: React + Vite + Tailwind + shadcn/ui (`artifacts/video-pipeline-ui`)
- **Backend**: Node.js + Express (`artifacts/api-server`)
- **Pipeline engine**: Python 11-stage orchestrator (`video-pipeline/`)
- **Shared libs**: `lib/api-spec` (OpenAPI), `lib/api-client-react` (generated hooks), `lib/api-zod`, `lib/db` (Drizzle ORM / PostgreSQL)

## How to Run

Both services start automatically via the **Project** workflow (runs in parallel):

| Service | Command | Port |
|---|---|---|
| API Server | `PORT=8080 pnpm --filter @workspace/api-server run dev` | 8080 |
| Frontend UI | `PORT=23455 BASE_PATH=/ pnpm --filter @workspace/video-pipeline-ui run dev` | 23455 |

The frontend is the primary preview (path `/`). The API is at `/api`.

## Pipeline Stages

1. Split script into TTS chunks
2. Text-to-speech via Voicer API
3. Stitch chunk audio
4. Trim/compress pauses
5. Word-level alignment (faster-whisper)
6. Build image prompts
7. Generate images (Atlas Cloud)
8. Build render timeline
9. Render draft video (ffmpeg)
10. Export final deliverable for CapCut
11. QC report

## API Keys

API keys are entered through the **API Keys** tab in the UI (not environment variables). They are stored in `video-pipeline/.local_secrets.json` (mode 0600, gitignored).

- `VOICER_API_KEY` — text-to-speech (stage 2), from voicer.mat3u.com
- `ATLAS_CLOUD_API_KEY` — image generation (stage 7), from atlascloud.ai

## Python Dependencies

Installed in `.pythonlibs`: `pydub`, `requests`, `pyyaml`, `faster-whisper` (and its transitive deps: ctranslate2, onnxruntime, numpy, etc.).

Install with: `python3 -m pip install pydub requests pyyaml faster-whisper`

## Database

PostgreSQL via Drizzle ORM (`lib/db`). `DATABASE_URL` is runtime-managed by Replit. The schema (`lib/db/src/schema/index.ts`) is currently empty — the pipeline is file-based and does not use the database at runtime.

## Project Structure

```
artifacts/
  api-server/       # Express backend (routes: pipeline, secrets, references, image-gen, storage)
  video-pipeline-ui/ # React frontend
lib/
  api-spec/         # OpenAPI spec + orval codegen config
  api-client-react/ # Generated React Query hooks
  api-zod/          # Zod schemas from OpenAPI
  db/               # Drizzle ORM schema + client
video-pipeline/
  run.py            # CLI entrypoint (python run.py --stage N)
  config.yaml       # All pipeline tunables (no secrets here)
  stages/           # 11 stage modules
  lib/              # Shared helpers (atlas client, manifest, references, prompts parser)
  webapp/           # orchestrator.py (web UI bridge), image_gen_orchestrator.py
  input/            # script.txt, image_prompts.txt (written by UI)
  output/           # final_for_capcut/final_video.mp4
```

## User Preferences

- Do not request API keys (VOICER_API_KEY, ATLAS_CLOUD_API_KEY) — user enters them via the UI.
- Keep existing project structure; do not restructure or migrate.
- Language of pipeline scripts/config: German (`project.language: "de"` in config.yaml).
