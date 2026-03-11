import { Router, type IRouter } from "express";
import { readFileSync } from "fs";
import path from "path";
import { fileURLToPath } from "url";

const router: IRouter = Router();

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DB_PATH = path.resolve(__dirname, "../python/reference_db.json");

router.get("/reference/substances", (_req, res) => {
  const db = JSON.parse(readFileSync(DB_PATH, "utf-8"));
  res.json(db.substances);
});

export default router;
