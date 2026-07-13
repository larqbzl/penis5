import { Router, type IRouter } from "express";
import { execFile, spawn } from "node:child_process";
import path from "node:path";
import fs from "node:fs";

const router: IRouter = Router();

// This route group is a thin wrapper: it never reimplements pipeline logic.
// It only (a) writes the script text file, (b) shells out to the Python
// orchestrator (which itself only calls the existing stages/*.py functions
// via run.py's STAGES registry), and (c) streams the finished video file.
// Built with esbuild into artifacts/api-server/dist/index.mjs, so
// import.meta.dirname at runtime is that dist/ dir, three levels below the
// monorepo root (dist -> api-server -> artifacts -> repo root).
const REPO_ROOT = path.resolve(import.meta.dirname, "../../../");
const PIPELINE_DIR = path.join(REPO_ROOT, "video-pipeline");
const ORCHESTRATOR = path.join(PIPELINE_DIR, "webapp", "orchestrator.py");
const PYTHON = path.join(REPO_ROOT, ".pythonlibs", "bin", "python3");
const SCRIPT_PATH = path.join(PIPELINE_DIR, "input", "script.txt");
const IMAGE_PROMPTS_PATH = path.join(PIPELINE_DIR, "input", "image_prompts.txt");
const FINAL_VIDEO_PATH = path.join(PIPELINE_DIR, "output", "final_for_capcut", "final_video.mp4");

function runOrchestrator(args: string[]): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((resolve) => {
    execFile(PYTHON, [ORCHESTRATOR, ...args], { cwd: PIPELINE_DIR, maxBuffer: 10 * 1024 * 1024 }, (err, stdout, stderr) => {
      resolve({ code: err && "code" in err && typeof err.code === "number" ? err.code : 0, stdout, stderr });
    });
  });
}

router.get("/pipeline/status", async (_req, res) => {
  const { stdout, stderr } = await runOrchestrator(["--status"]);
  try {
    res.json(JSON.parse(stdout));
  } catch {
    res.status(500).json({ error: "orchestrator returned invalid output", detail: stderr || stdout });
  }
});

router.post("/pipeline/run", async (req, res) => {
  const text = typeof req.body?.text === "string" ? req.body.text : undefined;
  if (text !== undefined) {
    if (!text.trim()) {
      res.status(400).json({ error: "Текст сценария пуст" });
      return;
    }
    fs.mkdirSync(path.dirname(SCRIPT_PATH), { recursive: true });
    fs.writeFileSync(SCRIPT_PATH, text, "utf-8");
  }

  // Image prompts (stage 7) are optional here — a run without them will
  // proceed through stages 1-6 and then fail clearly at stage 7 asking the
  // user to fill in the Картинки tab, rather than silently skipping images.
  const imagePromptsText =
    typeof req.body?.image_prompts_text === "string" ? req.body.image_prompts_text : undefined;
  if (imagePromptsText !== undefined && imagePromptsText.trim()) {
    fs.mkdirSync(path.dirname(IMAGE_PROMPTS_PATH), { recursive: true });
    fs.writeFileSync(IMAGE_PROMPTS_PATH, imagePromptsText, "utf-8");
  }

  // Spawn detached and unref: the web request returns immediately, the
  // pipeline keeps running in the background and reports progress via the
  // status files that /pipeline/status polls.
  const child = spawn(PYTHON, [ORCHESTRATOR, "--run"], {
    cwd: PIPELINE_DIR,
    detached: true,
    stdio: "ignore",
  });
  child.unref();

  res.json({ started: true });
});

// POST /pipeline/stop
// Signals a stop to the currently-running pipeline process (via a flag file
// the orchestrator polls between stages, and mid-batch during stage 7). The
// process itself is never killed: in-flight work finishes normally.
router.post("/pipeline/stop", async (_req, res) => {
  const { stdout, stderr } = await runOrchestrator(["--stop"]);
  try {
    res.json(JSON.parse(stdout));
  } catch {
    res.status(500).json({ ok: false, error: "orchestrator returned invalid output", detail: stderr || stdout });
  }
});

router.post("/pipeline/run-from", async (req, res) => {
  const from = typeof req.body?.from_stage === "number" ? req.body.from_stage : undefined;
  if (from === undefined || from < 1 || from > 11) {
    res.status(400).json({ error: "from_stage must be a number between 1 and 11" });
    return;
  }

  const child = spawn(PYTHON, [ORCHESTRATOR, "--run", "--from", String(from)], {
    cwd: PIPELINE_DIR,
    detached: true,
    stdio: "ignore",
  });
  child.unref();

  res.json({ started: true, from_stage: from });
});

router.post("/pipeline/reset", async (req, res) => {
  if (req.body?.confirm !== true) {
    res.status(400).json({ ok: false, error: "Сброс требует подтверждения" });
    return;
  }
  const { stdout, stderr } = await runOrchestrator(["--reset", "--confirm"]);
  try {
    res.json(JSON.parse(stdout));
  } catch {
    res.status(500).json({ ok: false, error: "orchestrator returned invalid output", detail: stderr || stdout });
  }
});

router.get("/pipeline/qc", async (_req, res) => {
  const { stdout, stderr } = await runOrchestrator(["--qc"]);
  try {
    res.json(JSON.parse(stdout));
  } catch {
    res.status(500).json({ available: false, error: stderr || stdout });
  }
});

router.get("/pipeline/download", (_req, res) => {
  if (!fs.existsSync(FINAL_VIDEO_PATH)) {
    res.status(404).json({ error: "Итоговое видео ещё не готово" });
    return;
  }
  res.download(FINAL_VIDEO_PATH, "final_video.mp4");
});

router.get("/pipeline/script", (_req, res) => {
  const text = fs.existsSync(SCRIPT_PATH) ? fs.readFileSync(SCRIPT_PATH, "utf-8") : "";
  res.json({ text });
});

export default router;
