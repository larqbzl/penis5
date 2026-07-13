import { Router, type IRouter, type Request, type Response } from "express";
import fs from "node:fs";
import path from "node:path";
import multer from "multer";

import { ObjectStorageService } from "../lib/objectStorage";

const router: IRouter = Router();
const objectStorageService = new ObjectStorageService();
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 15 * 1024 * 1024 } });

const REPO_ROOT = path.resolve(import.meta.dirname, "../../../");
const REFERENCES_FILE = path.join(REPO_ROOT, "video-pipeline", "webapp", "references.json");

const SLOTS = ["master_scene", "character", "typography"] as const;
type Slot = (typeof SLOTS)[number];

interface ReferenceRecord {
  url: string;
  objectPath: string;
  originalName: string;
  uploadedAt: string;
}

function readReferences(): Partial<Record<Slot, ReferenceRecord>> {
  try {
    if (fs.existsSync(REFERENCES_FILE)) {
      return JSON.parse(fs.readFileSync(REFERENCES_FILE, "utf-8"));
    }
  } catch {
    // corrupted file — treat as empty
  }
  return {};
}

function writeReferences(data: Partial<Record<Slot, ReferenceRecord>>): void {
  fs.mkdirSync(path.dirname(REFERENCES_FILE), { recursive: true });
  fs.writeFileSync(REFERENCES_FILE, JSON.stringify(data, null, 2), "utf-8");
}

function absoluteUrlFor(req: Request, relativePath: string): string {
  const proto = (req.get("x-forwarded-proto") || "https").split(",")[0].trim();
  return `${proto}://${req.get("host")}${relativePath}`;
}

// GET /api/references
router.get("/references", (_req: Request, res: Response) => {
  res.json({ references: readReferences() });
});

// POST /api/references/:slot  (multipart/form-data, field name "file")
router.post(
  "/references/:slot",
  upload.single("file"),
  async (req: Request, res: Response) => {
    const slot = req.params.slot as Slot;
    if (!SLOTS.includes(slot)) {
      res.status(400).json({ error: `Неизвестный слот: ${slot}. Ожидается один из: ${SLOTS.join(", ")}` });
      return;
    }
    if (!req.file) {
      res.status(400).json({ error: "Файл не получен" });
      return;
    }

    try {
      const uploadURL = await objectStorageService.getObjectEntityUploadURL();
      const putResp = await fetch(uploadURL, {
        method: "PUT",
        headers: { "Content-Type": req.file.mimetype || "application/octet-stream" },
        body: req.file.buffer,
      });
      if (!putResp.ok) {
        throw new Error(`Object storage PUT failed: ${putResp.status}`);
      }

      const objectPath = objectStorageService.normalizeObjectEntityPath(uploadURL);
      const relativeServePath = `/api/storage${objectPath}`;
      const record: ReferenceRecord = {
        url: absoluteUrlFor(req, relativeServePath),
        objectPath,
        originalName: req.file.originalname,
        uploadedAt: new Date().toISOString(),
      };

      const current = readReferences();
      current[slot] = record;
      writeReferences(current);

      // Respond immediately — record is on disk, URL is reachable right away.
      // ACL metadata is written asynchronously: the two extra GCS round-trips
      // (~3.5 s) happen in the background, cutting the user-visible wait from
      // ~6.7 s down to ~3.2 s. Atlas Cloud only fetches these images minutes
      // after generation starts, so the brief async window is safe.
      res.json({ ok: true, slot, reference: record });

      objectStorageService.trySetObjectEntityAclPolicy(uploadURL, {
        owner: "video-pipeline",
        visibility: "public",
      }).catch((err: unknown) => {
        req.log.error({ err }, "Background ACL set failed for reference slot %s", slot);
      });
    } catch (error) {
      req.log.error({ err: error }, "Error uploading reference image");
      res.status(500).json({ error: "Не удалось загрузить референс" });
    }
  },
);

// DELETE /api/references/:slot
router.delete("/references/:slot", (req: Request, res: Response) => {
  const slot = req.params.slot as Slot;
  if (!SLOTS.includes(slot)) {
    res.status(400).json({ error: `Неизвестный слот: ${slot}. Ожидается один из: ${SLOTS.join(", ")}` });
    return;
  }

  const current = readReferences();
  if (!current[slot]) {
    res.json({ ok: true, slot });
    return;
  }
  delete current[slot];
  writeReferences(current);
  res.json({ ok: true, slot });
});

export default router;
