import { Router, type IRouter } from "express";
import fs from "node:fs";
import path from "node:path";

const router: IRouter = Router();

const REPO_ROOT = path.resolve(import.meta.dirname, "../../../");
const SECRETS_FILE = path.join(REPO_ROOT, "video-pipeline", ".local_secrets.json");

// The canonical list of secrets the pipeline uses.
// FASTGEN_API_KEY was removed: stage 7 now uses Atlas Cloud exclusively.
const KNOWN_KEYS = ["VOICER_API_KEY", "ATLAS_CLOUD_API_KEY"];

function readSecretsFile(): Record<string, string> {
  try {
    if (fs.existsSync(SECRETS_FILE)) {
      return JSON.parse(fs.readFileSync(SECRETS_FILE, "utf-8"));
    }
  } catch {
    // corrupted file — treat as empty
  }
  return {};
}

function writeSecretsFile(data: Record<string, string>): void {
  fs.mkdirSync(path.dirname(SECRETS_FILE), { recursive: true });
  fs.writeFileSync(SECRETS_FILE, JSON.stringify(data, null, 2), { encoding: "utf-8", mode: 0o600 });
}

// GET /api/secrets/status
// Returns which keys are set (true/false), never the actual values.
// Also indicates whether the value comes from the local file or the environment.
router.get("/secrets/status", (_req, res) => {
  const stored = readSecretsFile();
  const result: Record<string, { set: boolean; source: "local" | "env" | "none" }> = {};

  for (const key of KNOWN_KEYS) {
    const fromLocal = !!(stored[key]?.trim());
    const fromEnv = !!(process.env[key]?.trim());
    result[key] = {
      set: fromLocal || fromEnv,
      source: fromLocal ? "local" : fromEnv ? "env" : "none",
    };
  }

  res.json({ keys: result });
});

// POST /api/secrets
// Body: { VOICER_API_KEY?: string, ATLAS_CLOUD_API_KEY?: string, ... }
// Saves non-empty values; omitting or sending "" clears the local override
// (env value, if any, still takes effect at runtime).
router.post("/secrets", (req, res) => {
  const body = req.body as Record<string, string>;
  if (!body || typeof body !== "object") {
    res.status(400).json({ ok: false, error: "body must be a JSON object" });
    return;
  }

  const current = readSecretsFile();
  const updated: Record<string, string> = { ...current };

  for (const key of KNOWN_KEYS) {
    if (Object.prototype.hasOwnProperty.call(body, key)) {
      const val = (body[key] ?? "").trim();
      if (val) {
        updated[key] = val;
      } else {
        delete updated[key]; // clear local override; env fallback still applies
      }
    }
  }

  writeSecretsFile(updated);

  // Return updated status (no values, just set/source)
  const stored = readSecretsFile();
  const status: Record<string, { set: boolean; source: "local" | "env" | "none" }> = {};
  for (const key of KNOWN_KEYS) {
    const fromLocal = !!(stored[key]?.trim());
    const fromEnv = !!(process.env[key]?.trim());
    status[key] = {
      set: fromLocal || fromEnv,
      source: fromLocal ? "local" : fromEnv ? "env" : "none",
    };
  }

  res.json({ ok: true, keys: status });
});

export default router;
