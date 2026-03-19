import { Router, type IRouter } from "express";
import { readFileSync } from "fs";
import path from "path";

const router: IRouter = Router();

// Resolved from workspace root (process.cwd()) so the path is correct
// whether running via tsx in dev or from the bundled dist/index.cjs in production.
const DB_PATH = path.resolve(
  process.cwd(),
  "artifacts/api-server/src/python/reference_db.json"
);

/** Normalise v2-schema substance (name_ru, color as array, no meltingPoint)
 *  to the v1-shape the frontend expects (name, color as string, meltingPoint null). */
function normalise(sub: Record<string, unknown>): Record<string, unknown> {
  return {
    ...sub,
    name: sub.name ?? sub.name_ru ?? "",
    color: Array.isArray(sub.color)
      ? (sub.color as string[]).join(", ")
      : (sub.color ?? ""),
    meltingPoint:  sub.meltingPoint  ?? null,
    boilingPoint:  sub.boilingPoint  ?? null,
    solubility:    sub.solubility    ?? null,
  };
}

router.get("/reference/substances", (_req, res) => {
  const db = JSON.parse(readFileSync(DB_PATH, "utf-8"));
  const substances = (db.substances as Record<string, unknown>[]).map(normalise);
  res.json(substances);
});

export default router;
