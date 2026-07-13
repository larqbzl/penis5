---
name: Imported pnpm workspace with orphaned artifacts
description: What to do when a fresh GitHub import has artifacts/*/.replit-artifact/artifact.toml files on disk but listArtifacts() returns empty and no workflows exist.
---

A project imported from GitHub can already contain fully-built `artifacts/<slug>/` packages with valid `.replit-artifact/artifact.toml` files (correct ports, paths, dev/production service definitions), yet `listArtifacts()` returns `[]` and no workflow exists — the platform's registration metadata doesn't travel with a git import.

`createArtifact()` cannot be reused here (it fails if `artifacts/<slug>/` already exists), and there is no explicit "adopt/repair" callback.

**What worked:** call `configureWorkflow` directly for each service, using the exact dev command and required env vars (`PORT`, `BASE_PATH`, etc.) read from that artifact's `artifact.toml` / vite config. Shortly after workflows come up, the platform auto-detects the `artifact.toml` files, registers the artifacts for real (`listArtifacts()` then lists them), and rewrites the workflow commands to the canonical managed form (stripping the manually-added env prefix). Restart the workflows once after that to pick up the canonical config.

**Why:** the shared reverse proxy already routes by reading each artifact's `artifact.toml` `paths`/`localPort` independently of workflow registration, so getting the process running with the right port/env is sufficient to bring the app up immediately; formal registration catches up automatically.
