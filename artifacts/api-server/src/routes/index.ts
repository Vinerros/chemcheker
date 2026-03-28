import { Router, type IRouter } from "express";
import healthRouter    from "./health";
import reportsRouter   from "./reports";
import referenceRouter from "./reference";
import ocrRouter       from "./ocr";

const router: IRouter = Router();

router.use(healthRouter);
router.use(reportsRouter);
router.use(referenceRouter);
router.use(ocrRouter);

export default router;
