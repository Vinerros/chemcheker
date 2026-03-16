import { Router, type IRouter, type Request, type Response } from "express";
import { spawn } from "child_process";
import multer from "multer";
import path from "path";
import { fileURLToPath } from "url";

const router: IRouter = Router();
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 50 * 1024 * 1024 } });

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const CHECKER_SCRIPT = path.resolve(__dirname, "../python/checker.py");

function runChecker(input: object): Promise<object> {
  return new Promise((resolve, reject) => {
    const proc = spawn("python3", [CHECKER_SCRIPT], {
      stdio: ["pipe", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";

    proc.stdout.on("data", (d: Buffer) => { stdout += d.toString(); });
    proc.stderr.on("data", (d: Buffer) => { stderr += d.toString(); });

    proc.on("close", (code) => {
      if (code !== 0) {
        reject(new Error(`Python checker exited with code ${code}: ${stderr}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout));
      } catch (e) {
        reject(new Error(`Failed to parse checker output: ${stdout.slice(0, 500)}`));
      }
    });

    proc.on("error", (err) => reject(err));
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
