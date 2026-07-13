import { Router, type IRouter } from "express";
import { execFile, spawn } from "node:child_process";
import path from "node:path";
import fs from "node:fs";

const router: IRouter = Router();

const REPO_ROOT = path.resolve(import.meta.dirname, "../../../");
const PIPELINE_DIR = path.join(REPO_ROOT, "video-pipeline");
const IMAGE_GEN_ORCHESTRATOR = path.join(PIPELINE_DIR, "webapp", "image_gen_orchestrator.py");
const PYTHON = path.join(REPO_ROOT, ".pythonlibs", "bin", "python3");
const PROMPTS_PATH = path.join(PIPELINE_DIR, "input", "image_prompts.txt");
const MASTER_PROMPT_PATH = path.join(PIPELINE_DIR, "webapp", "master_prompt.txt");
const STAGE_7_DIR = path.join(PIPELINE_DIR, "stage_7_images_raw");
const STAGE_7_MANIFEST = path.join(STAGE_7_DIR, "manifest.json");
const ORCHESTRATOR_LOCK = path.join(PIPELINE_DIR, "webapp", "status", "stage_7_images.lock");

function runController(args: string[]): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((resolve) => {
    execFile(
      PYTHON,
      [IMAGE_GEN_ORCHESTRATOR, ...args],
      { cwd: PIPELINE_DIR, maxBuffer: 20 * 1024 * 1024 },
      (err, stdout, stderr) => {
        resolve({ code: err && "code" in err && typeof err.code === "number" ? err.code : 0, stdout, stderr });
      },
    );
  });
}

// GET /api/image-gen/status
router.get("/image-gen/status", async (_req, res) => {
  const { stdout, stderr } = await runController(["--status"]);
  try {
    res.json(JSON.parse(stdout));
  } catch {
    res.status(500).json({ error: "controller returned invalid output", detail: stderr || stdout });
  }
});

// GET /api/image-gen/prompts
router.get("/image-gen/prompts", (_req, res) => {
  const text = fs.existsSync(PROMPTS_PATH) ? fs.readFileSync(PROMPTS_PATH, "utf-8") : "";
  res.json({ text });
});

// GET /api/image-gen/master-prompt
// Returns the saved master-style prompt that is prepended to every scene prompt
// before sending to Atlas Cloud.
router.get("/image-gen/master-prompt", (_req, res) => {
  const text = fs.existsSync(MASTER_PROMPT_PATH) ? fs.readFileSync(MASTER_PROMPT_PATH, "utf-8") : "";
  res.json({ text });
});

// POST /api/image-gen/master-prompt
// Body: { text: string }
router.post("/image-gen/master-prompt", (req, res) => {
  const { text = "" } = req.body as { text?: string };
  fs.mkdirSync(path.dirname(MASTER_PROMPT_PATH), { recursive: true });
  fs.writeFileSync(MASTER_PROMPT_PATH, String(text), "utf-8");
  res.json({ ok: true });
});

// POST /api/image-gen/retry/:index
// Resets a failed/pending entry in the manifest back to "pending" and starts
// a background orchestrator run (only that entry will be processed since all
// others are already "completed").
router.post("/image-gen/retry/:index", (req, res) => {
  const index = Number.parseInt(req.params.index, 10);
  if (!Number.isFinite(index) || index < 1) {
    res.status(400).json({ error: "Invalid index" });
    return;
  }

  if (!fs.existsSync(STAGE_7_MANIFEST)) {
    res.status(404).json({ error: "Манифест не найден — сначала запустите генерацию" });
    return;
  }

  let entries: Array<Record<string, unknown>>;
  try {
    entries = JSON.parse(fs.readFileSync(STAGE_7_MANIFEST, "utf-8"));
  } catch {
    res.status(500).json({ error: "Ошибка чтения манифеста" });
    return;
  }

  const entry = entries.find((e) => e["index"] === index);
  if (!entry) {
    res.status(404).json({ error: `Промт #${index} не найден в манифесте` });
    return;
  }
  if (entry["status"] === "completed") {
    res.json({ ok: false, error: `Промт #${index} уже выполнен успешно` });
    return;
  }

  // Reset to pending
  entry["status"] = "pending";
  entry["error"] = null;
  const tmpPath = STAGE_7_MANIFEST + ".tmp";
  fs.writeFileSync(tmpPath, JSON.stringify(entries, null, 2), "utf-8");
  fs.renameSync(tmpPath, STAGE_7_MANIFEST);

  // If standalone orchestrator is already running, the reset entry will be
  // picked up on the next run — tell the user.
  if (fs.existsSync(ORCHESTRATOR_LOCK)) {
    res.json({
      ok: true,
      queued: true,
      message: `Промт #${index} сброшен. Будет обработан после текущего запуска.`,
    });
    return;
  }

  // Prompts file must exist for the orchestrator to re-parse and match entries.
  if (!fs.existsSync(PROMPTS_PATH)) {
    res.json({
      ok: true,
      queued: false,
      message: `Промт #${index} сброшен. Загрузите файл промтов и запустите генерацию вручную.`,
    });
    return;
  }

  // Spawn orchestrator in background — only the reset entry runs (all others
  // are completed and will be skipped by the resumability logic).
  const child = spawn(
    PYTHON,
    [IMAGE_GEN_ORCHESTRATOR, "--start", "--prompts-file", PROMPTS_PATH],
    { cwd: PIPELINE_DIR, detached: true, stdio: "ignore" },
  );
  child.unref();

  res.json({ ok: true, started: true, message: `Промт #${index} сброшен — генерация запущена` });
});

// GET /api/image-gen/preview/:index
router.get("/image-gen/preview/:index", (req, res) => {
  const idx = Number.parseInt(req.params.index, 10);
  if (!Number.isFinite(idx) || idx < 1) {
    res.status(400).json({ error: "Invalid index" });
    return;
  }
  const stageDir = path.join(PIPELINE_DIR, "stage_7_images_raw");
  const candidates = ["jpg", "jpeg", "png", "webp"].map((ext) =>
    path.join(stageDir, `image_${String(idx).padStart(4, "0")}.${ext}`),
  );
  const match = candidates.find((p) => fs.existsSync(p));
  if (!match) {
    res.status(404).json({ error: "Изображение ещё не готово" });
    return;
  }
  res.sendFile(match);
});

export default router;
