import { Router, type IRouter, type Request, type Response } from "express";
import { spawn } from "child_process";
import { existsSync } from "fs";
import multer from "multer";
import path from "path";

const router: IRouter = Router();
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 50 * 1024 * 1024 } });

/**
 * Locate the python directory at startup.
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
  return candidates[0];
}

const CHECKER_SCRIPT = path.join(findPythonDir(), "checker.py");

const CHECKER_TIMEOUT_MS = 120_000; // 2 minutes — OCR multi-strategy can take time

function runChecker(input: object): Promise<object> {
  return new Promise((resolve, reject) => {
    const proc = spawn("python3", [CHECKER_SCRIPT], {
      stdio: ["pipe", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";
    let settled = false;

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        proc.kill("SIGKILL");
        reject(new Error("Checker timed out after 120 s"));
      }
    }, CHECKER_TIMEOUT_MS);

    proc.stdout.on("data", (d: Buffer) => { stdout += d.toString(); });
    proc.stderr.on("data", (d: Buffer) => { stderr += d.toString(); });

    proc.on("close", (code) => {
      clearTimeout(timer);
      if (settled) return;
      settled = true;
      if (code !== 0) {
        reject(new Error(`Python checker exited with code ${code}: ${stderr.slice(0, 500)}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout));
      } catch (e) {
        reject(new Error(`Failed to parse checker output: ${stdout.slice(0, 500)}`));
      }
    });

    proc.on("error", (err) => {
      clearTimeout(timer);
      if (!settled) { settled = true; reject(err); }
    });

    proc.stdin.write(JSON.stringify(input));
    proc.stdin.end();
  });
}

router.post("/reports/check", upload.single("file"), async (req: Request, res: Response): Promise<void> => {
  if (!req.file) {
    res.status(400).json({ error: "No file uploaded. Please upload a .docx or .pdf file." });
    return;
  }

  const allowedExt = [".docx", ".pdf", ".txt", ".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".gif"];
  const ext = path.extname(req.file.originalname).toLowerCase();
  if (!allowedExt.includes(ext)) {
    res.status(400).json({ error: `Unsupported file format: ${ext}. Use .docx, .pdf, .txt, or an image file (.jpg, .png, .bmp, etc.)` });
    return;
  }

  const fileBytes = req.file.buffer.toString("base64");
  const input = {
    file_bytes_b64: fileBytes,
    filename: req.file.originalname,
  };

  const result = await runChecker(input);
  res.json(result);
});

router.post("/reports/check-text", async (req: Request, res: Response): Promise<void> => {
  const { text, filename } = req.body as { text?: string; filename?: string };

  if (!text || text.trim().length === 0) {
    res.status(400).json({ error: "No text provided." });
    return;
  }

  const input = {
    text,
    filename: filename || "report.txt",
  };

  const result = await runChecker(input);
  res.json(result);
});

export default router;
