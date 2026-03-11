import { Router, type IRouter } from "express";
import healthRouter from "./health";
import reportsRouter from "./reports";
import referenceRouter from "./reference";

const router: IRouter = Router();

router.use(healthRouter);
router.use(reportsRouter);
router.use(referenceRouter);

export default router;
