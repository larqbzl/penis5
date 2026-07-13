import { Router, type IRouter } from "express";
import healthRouter from "./health";
import pipelineRouter from "./pipeline";
import secretsRouter from "./secrets";
import storageRouter from "./storage";
import referencesRouter from "./references";
import imageGenRouter from "./image-gen";

const router: IRouter = Router();

router.use(healthRouter);
router.use(pipelineRouter);
router.use(secretsRouter);
router.use(storageRouter);
router.use(referencesRouter);
router.use(imageGenRouter);

export default router;
