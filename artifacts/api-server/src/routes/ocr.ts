import { Router, type IRouter, type Request, type Response } from "express";
import { spawn } from "child_process";
import { existsSync } from "fs";
import multer from "multer";
import path from "path";

const router: IRouter = Router();

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: 50 * 1024 * 1024 },
});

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

const OCR_SCRIPT      = path.join(findPythonDir(), "ocr_pipeline.py");
const OCR_TIMEOUT_MS  = 120_000;

function runOcr(input: object): Promise<object> {
  return new Promise((resolve, reject) => {
    const proc = spawn("python3", [OCR_SCRIPT], {
      stdio: ["pipe", "pipe", "pipe"],
    });

    let stdout   = "";
    let stderr   = "";
    let settled  = false;

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        proc.kill("SIGKILL");
        reject(new Error("OCR timed out after 120 s"));
      }
    }, OCR_TIMEOUT_MS);

    proc.stdout.on("data", (d: Buffer) => { stdout += d.toString(); });
    proc.stderr.on("data", (d: Buffer) => { stderr += d.toString(); });

    proc.on("close", (code) => {
      clearTimeout(timer);
      if (settled) return;
      settled = true;
      if (code !== 0) {
        reject(new Error(`OCR exited with code ${code}: ${stderr.slice(0, 500)}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout));
      } catch {
        reject(new Error(`Failed to parse OCR output: ${stdout.slice(0, 200)}`));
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

const ALLOWED_EXTS = new Set([
  ".jpg", ".jpeg", ".png", ".bmp",
  ".tiff", ".tif", ".webp", ".gif", ".pdf",
]);

router.post(
  "/ocr",
  upload.single("file"),
  async (req: Request, res: Response): Promise<void> => {
    if (!req.file) {
      res.status(400).json({ error: "No file uploaded. Please upload an image or PDF." });
      return;
    }

    const ext = path.extname(req.file.originalname).toLowerCase();
    if (!ALLOWED_EXTS.has(ext)) {
      res.status(400).json({
        error: `Unsupported format: ${ext}. Supported: JPG, PNG, BMP, TIFF, WEBP, PDF.`,
      });
      return;
    }

    const input = {
      file_bytes_b64: req.file.buffer.toString("base64"),
      filename:       req.file.originalname,
    };

    try {
      const result = await runOcr(input);
      res.json(result);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      res.status(500).json({ error: msg });
    }
  },
);

export default router;
