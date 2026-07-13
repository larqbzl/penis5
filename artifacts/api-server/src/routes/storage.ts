import { Readable } from "stream";
import { Router, type IRouter, type Request, type Response } from "express";

import { ObjectNotFoundError, ObjectStorageService } from "../lib/objectStorage";

const router: IRouter = Router();
const objectStorageService = new ObjectStorageService();

// GET /api/storage/objects/*
//
// Serves object entities from PRIVATE_OBJECT_DIR. This project has no auth
// layer (single-operator internal tool — see secrets.ts/pipeline.ts, which
// are equally unauthenticated), so objects are served purely by their ACL
// policy: only files explicitly marked visibility "public" (the 3 style
// references uploaded via /api/references) are ever returned; anything
// without a public ACL policy 404s. This is the URL Atlas Cloud (an
// external service) fetches reference images from, so it must be an
// unauthenticated GET.
router.get("/storage/objects/*path", async (req: Request, res: Response) => {
  try {
    const raw = req.params.path;
    const wildcardPath = Array.isArray(raw) ? raw.join("/") : raw;
    const objectPath = `/objects/${wildcardPath}`;
    const objectFile = await objectStorageService.getObjectEntityFile(objectPath);

    const aclPolicy = await objectFile.getMetadata().then(
      ([metadata]) => {
        const raw = metadata?.metadata?.["custom:aclPolicy"];
        return raw ? JSON.parse(raw as string) : null;
      },
      () => null,
    );
    if (!aclPolicy || aclPolicy.visibility !== "public") {
      res.status(404).json({ error: "Object not found" });
      return;
    }

    const response = await objectStorageService.downloadObject(objectFile);

    res.status(response.status);
    response.headers.forEach((value, key) => res.setHeader(key, value));

    if (response.body) {
      const nodeStream = Readable.fromWeb(response.body as ReadableStream<Uint8Array>);
      nodeStream.pipe(res);
    } else {
      res.end();
    }
  } catch (error) {
    if (error instanceof ObjectNotFoundError) {
      res.status(404).json({ error: "Object not found" });
      return;
    }
    req.log.error({ err: error }, "Error serving object");
    res.status(500).json({ error: "Failed to serve object" });
  }
});

export default router;
