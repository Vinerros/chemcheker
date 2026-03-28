import { Router, type IRouter } from "express";
import { readFileSync, existsSync } from "fs";
import path from "path";

const router: IRouter = Router();

/**
 * Locate the python data directory at startup.
 * In dev, pnpm sets CWD to the package root (artifacts/api-server/),
 * so the python dir is directly at src/python.
 * In production the server runs from the workspace root, so it is at
 * artifacts/api-server/src/python.
 */
function findPythonDir(): string {
  const candidates = [
    path.resolve(process.cwd(), "src/python"),
    path.resolve(process.cwd(), "artifacts/api-server/src/python"),
  ];
  for (const c of candidates) {
    if (existsSync(c)) return c;
  }
  // Last-resort: return first candidate and let the runtime error surface
  return candidates[0];
}

const PYTHON_DIR = findPythonDir();
const DB_PATH = path.join(PYTHON_DIR, "reference_db.json");

interface SolubilityWater {
  value:         number | null;
  units:         string;
  temperatureC:  number;
  qualitative:   string;
}

/** Normalise a substance from the DB schema to the shape the frontend expects. */
function normalise(sub: Record<string, unknown>): Record<string, unknown> {
  // Resolve effective solubility: prefer solubilityWater when populated
  const sw = sub.solubilityWater as SolubilityWater | undefined;
  let solubilityEffective: string | null = null;
  if (sw?.value != null) {
    solubilityEffective = `${sw.value} ${sw.units} at ${sw.temperatureC}°C`;
  } else if (sw?.qualitative) {
    solubilityEffective = sw.qualitative;
  } else if (Array.isArray(sub.solubility)) {
    solubilityEffective = (sub.solubility as string[])[0] ?? null;
  } else {
    solubilityEffective = (sub.solubility as string) ?? null;
  }

  return {
    ...sub,
    // Name
    name:  sub.name  ?? sub.name_ru ?? "",
    // Color: normalise list → comma-joined string
    color: Array.isArray(sub.color)
      ? (sub.color as string[]).join(", ")
      : (sub.color ?? ""),
    // Legacy physical constants (absent in v2 DB; kept null for compatibility)
    meltingPoint:  sub.meltingPoint  ?? null,
    boilingPoint:  sub.boilingPoint  ?? null,
    // New extended fields with safe defaults
    meltingPointC:      sub.meltingPointC      ?? null,
    decompositionTempC: sub.decompositionTempC ?? null,
    stability: sub.stability ?? {
      air: "unknown", light: "unknown", moisture: "unknown", notes: ""
    },
    solubilityWater: sw ?? {
      value: null, units: "g/100 mL", temperatureC: 20, qualitative: ""
    },
    // Resolved display value — frontend should prefer this
    solubilityEffective,
    // Keep legacy solubility field as-is
    solubility: Array.isArray(sub.solubility)
      ? (sub.solubility as string[])[0] ?? null
      : (sub.solubility ?? null),
  };
}

router.get("/reference/substances", (_req, res) => {
  const db = JSON.parse(readFileSync(DB_PATH, "utf-8"));
  const substances = (db.substances as Record<string, unknown>[]).map(normalise);
  res.json(substances);
});

export default router;
