#!/usr/bin/env python3
"""
OCR pipeline for chemistry lab reports — zone-based segmentation.

Input  (stdin JSON): { "file_bytes_b64": "<base64>", "filename": "<name>" }
Output (stdout JSON):
  {
    "raw_text": "...",
    "normalized_text": "...",
    "sections": {
      "header":                 { "raw_text": "..." },
      "left_column_substances": {
          "rows": [
            { "raw_line": "...", "normalized_line": "...",
              "formula": "AgNO3|null", "confidence": "high|medium|low",
              "mean_conf_score": 72.5 }
          ],
          "total_rows": 12,
          "rows_with_formula": 8
      },
      "right_column_safety":    { "raw_text": "..." },
      "right_column_reagents":  { "raw_text": "..." }
    },
    "found_formulas": ["H2SO4", ...],
    "low_confidence_fragments": ["...", ...]
  }
"""
from __future__ import annotations

import sys
import json
import base64
import re
import io
from typing import Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import cv2
import fitz
import pytesseract
from PIL import Image

# ── constants ──────────────────────────────────────────────────────────────────

TESSERACT_LANG      = "rus+eng"
CONF_BLOCK          = "--psm 6 --oem 1"   # block of text (full zone)
CONF_LINE           = "--psm 7 --oem 1"   # single line

HIGH_CONF           = 65
MED_CONF            = 40
LOW_CONF_THRESHOLD  = 50   # for legacy low-conf-fragment detection

# Minimum row height in pixels (after upscaling) to keep a row
MIN_ROW_H = 18

# ── chemical normalisation rules ───────────────────────────────────────────────

FORMULA_FIXES: list[tuple[str, str]] = [
    (r'AgN[O0]3',                         'AgNO3'),
    (r'H2S[O0]4',                         'H2SO4'),
    (r'H2S[O0]3',                         'H2SO3'),
    (r'Na2S[O0]4',                        'Na2SO4'),
    (r'Na2S[O0]3',                        'Na2SO3'),
    (r'FeS[O0]4',                         'FeSO4'),
    (r'Fe2[(\s]*S[O0]4[)]*3',            'Fe2(SO4)3'),
    (r'CuS[O0]4',                         'CuSO4'),
    (r'K2S[O0]4',                         'K2SO4'),
    (r'MgS[O0]4',                         'MgSO4'),
    (r'BaS[O0]4',                         'BaSO4'),
    (r'ZnS[O0]4',                         'ZnSO4'),
    (r'Al2[(\s]*S[O0]4[)]*3',            'Al2(SO4)3'),
    (r'\bPBI2\b',                          'PbI2'),
    (r'\bPbI\b',                           'PbI2'),
    # Hydrates: "CrCl3 6H2O" → "CrCl3·6H2O"
    (r'([A-Za-z0-9\(\)\[\]]+)\s+(\d+H2O)\b',   r'\1·\2'),
    (r'([A-Za-z0-9\(\)\[\]]+)[·•\*](\d+H2O)\b', r'\1·\2'),
    # Bracket spacing: "K3 [Fe(CN)6]" → "K3[Fe(CN)6]"
    (r'K3\s*\[Fe\(CN\)6\]',  'K3[Fe(CN)6]'),
    (r'K4\s*\[Fe\(CN\)6\]',  'K4[Fe(CN)6]'),
    (r'(\w)\s+\[',            r'\1['),
    (r'\]\s+(\w)',            r']\1'),
    # Generic 0→O in formula context
    (r'([BCNOFPSKMV])0(\d)',  r'\g<1>O\2'),
    (r'(\d)0([A-Z])',         r'\g<1>O\2'),
]

TEXT_NORMALIZATION: list[tuple[str, str]] = [
    (r'\bтв(?:\.|\b)',                              'твёрдое'),
    (r'\bжидк(?:\.|\b)',                             'жидкость'),
    (r'\bж(?:\.)?\s+в(?=\s)',                        'жидкость в'),
    (r'\bгаз(?:\.|\b)',                              'газ'),
    (r'\bб[\s/]?ц(?:\.|\b)',                        'бесцветный'),
    (r'\bоч(?:\.)?\s*хор(?:\.)?\s*раств(?:\.|\b)',  'очень хорошо растворимый'),
    (r'\bмал(?:\.)?\s*раств(?:\.|\b)',               'малорастворимый'),
    (r'\bхор(?:\.)?\s*раств(?:\.|\b)',               'хорошо растворимый'),
    (r'\bнераств(?:\.|\b)',                          'нерастворимый'),
    (r'\bраств(?:\.|\b)',                            'растворимый'),
    (r'\bгигр(?:\.|\b)',                             'гигроскопичный'),
    (r'\bразл(?:\.|\b)',                             'разлагается'),
    (r'\bвозг(?:\.|\b)',                             'возгоняется'),
    (r'\bуст(?:\.|\b)',                              'устойчив'),
]

_FORMULA_RE = re.compile(
    r'\b'
    r'(?:[A-Z][a-z]?\d*){1,}'
    r'(?:\([A-Za-z0-9]+\)\d*)*'
    r'(?:\[[A-Za-z0-9\(\)]+\]\d*)*'
    r'(?:[·]\d*H2O)?'
    r'\b'
)

# ── image loading ──────────────────────────────────────────────────────────────

def load_images(data: bytes, filename: str) -> list[np.ndarray]:
    """Return list of BGR images from PDF pages or a single image file."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    images: list[np.ndarray] = []
    if ext == "pdf":
        doc = fitz.open(stream=data, filetype="pdf")
        for page in doc:
            mat = fitz.Matrix(300 / 72, 300 / 72)
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, 3)
            images.append(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        doc.close()
    else:
        nparr = np.frombuffer(data, dtype=np.uint8)
        img   = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is not None:
            images.append(img)
        else:
            pil = Image.open(io.BytesIO(data)).convert("RGB")
            images.append(cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR))
    return images

# ── geometric correction ───────────────────────────────────────────────────────

def _order_corners(pts: np.ndarray) -> np.ndarray:
    s    = pts.sum(axis=1)
    diff = np.diff(pts, axis=1)
    rect = np.zeros((4, 2), dtype="float32")
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def perspective_correct(img: np.ndarray) -> np.ndarray:
    gray  = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur  = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cnts    = sorted(cnts, key=cv2.contourArea, reverse=True)[:8]
    img_area = img.shape[0] * img.shape[1]
    for c in cnts:
        peri  = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4 and cv2.contourArea(c) > 0.25 * img_area:
            rect = _order_corners(approx.reshape(4, 2).astype("float32"))
            tl, tr, br, bl = rect
            w = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
            h = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
            if w < 100 or h < 100:
                break
            dst = np.array([[0,0],[w-1,0],[w-1,h-1],[0,h-1]], dtype="float32")
            M   = cv2.getPerspectiveTransform(rect, dst)
            return cv2.warpPerspective(img, M, (w, h))
    return img


def crop_margins(img: np.ndarray, frac: float = 0.015) -> np.ndarray:
    h, w = img.shape[:2]
    my, mx = int(h * frac), int(w * frac)
    return img[my: h - my, mx: w - mx]

# ── table structure detection ──────────────────────────────────────────────────

def _detect_lines_morph(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Isolate horizontal and vertical lines via morphological opening.
    Returns (h_mask, v_mask) — white pixels mark detected lines.
    """
    h, w = gray.shape
    # Binarise with Otsu (inverted: lines white, background black)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)

    # Horizontal lines: kernel much wider than tall
    kw = max(w // 5, 40)
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kw, 1))
    h_mask   = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel, iterations=2)

    # Vertical lines: kernel much taller than wide
    kh = max(h // 5, 40)
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, kh))
    v_mask   = cv2.morphologyEx(binary, cv2.MORPH_OPEN, v_kernel, iterations=2)

    return h_mask, v_mask


def _peak_positions(projection: np.ndarray, min_val_frac: float = 0.15) -> list[int]:
    """
    Find centre positions of 'on' runs in a 1-D projection array.
    min_val_frac: fraction of max to use as threshold.
    """
    if projection.max() == 0:
        return []
    threshold = projection.max() * min_val_frac
    positions: list[int] = []
    in_run = False
    run_start = 0
    for i, v in enumerate(projection):
        if v >= threshold and not in_run:
            in_run = True
            run_start = i
        elif v < threshold and in_run:
            in_run = False
            positions.append((run_start + i) // 2)
    if in_run:
        positions.append((run_start + len(projection)) // 2)
    return positions


def detect_table_structure(img_bgr: np.ndarray) -> dict[str, Any]:
    """
    Detect horizontal table lines and the main vertical column divider.
    Returns dict with:
        h_ys    – list[int]  y-coords of horizontal lines (in img space)
        div_x   – int        x-coord of main column divider
        header_y– int        first content row start
    Falls back to proportional estimates if detection is poor.
    """
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    h_mask, v_mask = _detect_lines_morph(gray)

    # Horizontal lines: project v_mask columns → row sums
    h_proj = h_mask.sum(axis=1).astype(np.float32)
    h_ys   = _peak_positions(h_proj, min_val_frac=0.2)

    # Vertical lines: project h_mask rows → col sums
    v_proj = v_mask.sum(axis=0).astype(np.float32)
    v_xs   = _peak_positions(v_proj, min_val_frac=0.2)

    # Determine header_y: first horizontal line below top 5%
    header_candidates = [y for y in h_ys if y > h * 0.05]
    header_y = header_candidates[0] if header_candidates else int(h * 0.18)

    # Determine vertical divider: vertical line closest to the 40–55% mark
    target = int(w * 0.47)
    mid_candidates = [x for x in v_xs if w * 0.25 < x < w * 0.75]
    if mid_candidates:
        div_x = min(mid_candidates, key=lambda x: abs(x - target))
    else:
        div_x = int(w * 0.47)     # fallback

    return {
        "h_ys":     h_ys,
        "div_x":    div_x,
        "header_y": header_y,
    }

# ── per-zone preprocessing ─────────────────────────────────────────────────────

def binarize(img: np.ndarray, target_w: int = 1400, denoise: bool = True) -> np.ndarray:
    """
    Grayscale → upscale → [optional denoise] → CLAHE → adaptive threshold → binary image.
    Set denoise=False for row-level crops (the column was already denoised globally).
    Handles both BGR colour images and already-grayscale inputs.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if len(img.shape) == 3 else img.copy()
    h, w = gray.shape
    # Resize to target_w (both upscale and downscale) for consistent OCR speed
    if w != target_w:
        scale = target_w / w
        interp = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
        gray  = cv2.resize(gray, (target_w, int(h * scale)), interpolation=interp)
    if denoise:
        # Bilateral filter: preserves edges, much faster than NLM denoising
        gray = cv2.bilateralFilter(gray, d=7, sigmaColor=30, sigmaSpace=30)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray  = clahe.apply(gray)
    binary = cv2.adaptiveThreshold(
        gray, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY,
        blockSize=31, C=10,
    )
    return binary

# ── row splitting ──────────────────────────────────────────────────────────────

def _content_rows(gray_col: np.ndarray) -> list[int]:
    """
    Find horizontal split points inside a column image using:
      1. Detected horizontal lines (morphological)
      2. Whitespace gaps between text runs (projection profile)
    Returns a merged, sorted list of y cut-positions.
    """
    h, w = gray_col.shape
    if h < 20:
        return []

    # ── method 1: morphological line detection ──
    _, binary_inv = cv2.threshold(gray_col, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    kw      = max(w // 3, 20)
    h_kern  = cv2.getStructuringElement(cv2.MORPH_RECT, (kw, 1))
    h_lines = cv2.morphologyEx(binary_inv, cv2.MORPH_OPEN, h_kern, iterations=2)
    h_proj  = h_lines.sum(axis=1).astype(np.float32)
    line_ys = _peak_positions(h_proj, min_val_frac=0.25)

    # ── method 2: whitespace gap analysis ──
    # Binarise (text = dark on white background)
    _, binary_text = cv2.threshold(gray_col, 200, 255, cv2.THRESH_BINARY)
    # Count dark pixels per row (inverted: dark = text)
    row_dark = (255 - binary_text).sum(axis=1).astype(np.float32)
    # Smooth to merge near-empty rows
    kernel_1d = np.ones(3, dtype=np.float32) / 3
    row_dark  = np.convolve(row_dark, kernel_1d, mode='same')
    # Find rows with very few dark pixels (gaps between text blocks)
    gap_thresh = row_dark.max() * 0.04 if row_dark.max() > 0 else 1
    gap_ys: list[int] = []
    in_gap  = False
    gap_start = 0
    for i, v in enumerate(row_dark):
        if v <= gap_thresh and not in_gap:
            in_gap = True
            gap_start = i
        elif v > gap_thresh and in_gap:
            in_gap = False
            gap_mid = (gap_start + i) // 2
            if i - gap_start >= 4:   # gap must be at least 4px tall
                gap_ys.append(gap_mid)
    if in_gap and h - gap_start >= 4:
        gap_ys.append((gap_start + h) // 2)

    # Merge both sets, de-duplicate nearby positions
    combined = sorted(set(line_ys + gap_ys))
    merged: list[int] = []
    for y in combined:
        if not merged or y - merged[-1] > 8:
            merged.append(y)

    return merged


def find_row_cuts(col_bgr: np.ndarray) -> list[tuple[int, int]]:
    """
    Find (y_start, y_end) pairs for each content row in a column image.
    Returns boundaries in the original image's pixel coordinates.
    """
    if col_bgr is None or col_bgr.size == 0:
        return []

    h, w = col_bgr.shape[:2]
    # Upscale for better detection resolution
    scale  = max(1.0, 1200 / max(w, 1))
    col_up = cv2.resize(col_bgr, (int(w * scale), int(h * scale)),
                        interpolation=cv2.INTER_CUBIC)
    gray_up = cv2.cvtColor(col_up, cv2.COLOR_BGR2GRAY)

    cut_ys_up = _content_rows(gray_up)
    cut_ys = [int(y / scale) for y in cut_ys_up]

    boundaries = sorted(set([0] + cut_ys + [h]))
    pairs: list[tuple[int, int]] = []
    for i in range(len(boundaries) - 1):
        y0, y1 = boundaries[i], boundaries[i + 1]
        if (y1 - y0) >= MIN_ROW_H:
            pairs.append((y0, y1))
    return pairs

# ── single-row OCR ─────────────────────────────────────────────────────────────

def ocr_single_row(row_binary: np.ndarray) -> tuple[str, float]:
    """
    OCR a single row from an already-binarized image slice.
    Returns (text, mean_word_confidence 0-100).
    Uses PSM 7 (single text line) for focused recognition.
    row_binary must be a grayscale binary (0/255) numpy array.

    Uses one image_to_data call (avoids double Tesseract invocation).
    """
    h, w = row_binary.shape[:2]
    # Ensure minimum height for Tesseract reliability
    if h < 48:
        scale      = 48 / h
        row_binary = cv2.resize(row_binary, (int(w * scale), 48),
                                interpolation=cv2.INTER_NEAREST)

    pil  = Image.fromarray(row_binary)
    data = pytesseract.image_to_data(
        pil, lang=TESSERACT_LANG, config=CONF_LINE,
        output_type=pytesseract.Output.DICT,
    )
    words_text  = [str(w) for w, c in zip(data["text"], data["conf"])
                   if str(w).strip() and int(c) >= 0]
    confs       = [int(c) for c, w in zip(data["conf"], data["text"])
                   if str(w).strip() and int(c) >= 0]
    text        = " ".join(words_text).strip()
    mean_conf   = float(np.mean(confs)) if confs else 0.0
    return text, mean_conf

# ── OCR large zone (for header / right columns) ────────────────────────────────

def ocr_zone(zone_bgr: np.ndarray, target_w: int = 700,
             denoise: bool = False) -> tuple[str, list[dict[str, Any]]]:
    """
    OCR a rectangular zone with block PSM.
    target_w and denoise are tuneable per call-site.
    Default: 700px width, no bilateral denoising (fast path).
    """
    if zone_bgr is None or zone_bgr.size == 0:
        return "", []
    binary = binarize(zone_bgr, target_w=target_w, denoise=denoise)
    pil    = Image.fromarray(binary)
    text   = pytesseract.image_to_string(pil, lang=TESSERACT_LANG, config=CONF_BLOCK)
    data   = pytesseract.image_to_data(
        pil, lang=TESSERACT_LANG, config=CONF_BLOCK,
        output_type=pytesseract.Output.DICT,
    )
    words = [
        {"word": w, "conf": int(c)}
        for w, c in zip(data["text"], data["conf"])
        if str(w).strip() and int(c) >= 0
    ]
    return text.strip(), words

# ── text normalization ─────────────────────────────────────────────────────────

def normalize_formulas(text: str) -> str:
    for pat, rep in FORMULA_FIXES:
        text = re.sub(pat, rep, text)
    return text


def normalize_abbreviations(text: str) -> str:
    for pat, rep in TEXT_NORMALIZATION:
        text = re.sub(pat, rep, text, flags=re.IGNORECASE)
    return text


def normalize(text: str) -> str:
    text = normalize_formulas(text)
    text = normalize_abbreviations(text)
    text = re.sub(r"[ \t]{2,}", "  ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_formulas(text: str) -> list[str]:
    candidates = _FORMULA_RE.findall(text)
    seen: set[str] = set()
    result: list[str] = []
    for c in candidates:
        c = c.strip()
        if len(c) < 3 or not c[0].isupper():
            continue
        if not re.search(r"\d|\(|\[", c):
            continue
        if re.fullmatch(r"[A-Z][a-z]?\d+", c) and len(c) < 4:
            continue
        if c not in seen:
            seen.add(c)
            result.append(c)
    return result


def extract_formula_from_line(text: str) -> Optional[str]:
    """Return the first plausible chemical formula found in a single line."""
    normed = normalize_formulas(text)
    for c in _FORMULA_RE.findall(normed):
        c = c.strip()
        if len(c) < 3 or not c[0].isupper():
            continue
        if not re.search(r"\d|\(|\[", c):
            continue
        if re.fullmatch(r"[A-Z][a-z]?\d+", c) and len(c) < 4:
            continue
        return c
    return None


def confidence_label(score: float) -> str:
    if score >= HIGH_CONF:
        return "high"
    if score >= MED_CONF:
        return "medium"
    return "low"


def group_low_conf(words: list[dict[str, Any]]) -> list[str]:
    fragments: list[str] = []
    buf: list[str] = []
    for wd in words:
        if 0 <= wd["conf"] < LOW_CONF_THRESHOLD:
            buf.append(wd["word"])
        else:
            if buf:
                frag = " ".join(buf).strip()
                if len(frag) > 2:
                    fragments.append(frag)
                buf = []
    if buf:
        frag = " ".join(buf).strip()
        if len(frag) > 2:
            fragments.append(frag)
    return fragments

# ── substances column processor ────────────────────────────────────────────────

def _ocr_column_block(col_binary: np.ndarray) -> list[tuple[str, float]]:
    """
    Run ONE `image_to_data` call on the whole binarized column with PSM 4
    (single column of variable-size text) and split the results by Tesseract's
    internal line_num field.  Returns list of (line_text, mean_confidence).
    """
    pil  = Image.fromarray(col_binary)
    data = pytesseract.image_to_data(
        pil, lang=TESSERACT_LANG,
        config="--psm 4 --oem 1",
        output_type=pytesseract.Output.DICT,
    )

    # Group words by (block_num, par_num, line_num)
    line_buckets: dict[tuple[int, int, int], list[tuple[str, int]]] = {}
    for txt, conf, blk, par, lin in zip(
        data["text"], data["conf"],
        data["block_num"], data["par_num"], data["line_num"],
    ):
        txt = str(txt)
        if not txt.strip():
            continue
        c = int(conf)
        if c < 0:
            continue
        key = (blk, par, lin)
        line_buckets.setdefault(key, []).append((txt, c))

    # Sort buckets by their key order and assemble lines
    lines: list[tuple[str, float]] = []
    for key in sorted(line_buckets):
        bucket = line_buckets[key]
        words  = [w for w, _ in bucket]
        confs  = [c for _, c in bucket]
        line_text = " ".join(words)
        mean_c    = float(np.mean(confs)) if confs else 0.0
        if line_text.strip():
            lines.append((line_text, mean_c))

    return lines


def process_substances_column(col_bgr: np.ndarray) -> dict[str, Any]:
    """
    OCR the left-column substances block.

    Strategy:
      1. Binarize the WHOLE column once (with bilateral denoising).
      2. Run ONE Tesseract call (PSM 4 — single column) and split by line_num.
         → This is 15× faster than per-row OCR and gives equivalent row separation.
      3. Per-line: normalise, extract formula.
    """
    if col_bgr is None or col_bgr.size == 0:
        return {"rows": [], "total_rows": 0, "rows_with_formula": 0}

    # Binarize the whole column once
    col_binary = binarize(col_bgr, target_w=800, denoise=True)

    # One OCR call, split by internal line numbers
    raw_lines = _ocr_column_block(col_binary)

    row_records: list[dict[str, Any]] = []
    for raw_line, score in raw_lines:
        if not raw_line.strip():
            continue

        norm_line = normalize(raw_line)
        formula   = extract_formula_from_line(norm_line) or extract_formula_from_line(raw_line)

        row_records.append({
            "raw_line":        raw_line,
            "normalized_line": norm_line,
            "formula":         formula,
            "confidence":      confidence_label(score),
            "mean_conf_score": round(score, 1),
        })

    rows_with_formula = sum(1 for r in row_records if r["formula"])

    return {
        "rows":              row_records,
        "total_rows":        len(row_records),
        "rows_with_formula": rows_with_formula,
    }

# ── right column splitter ──────────────────────────────────────────────────────

def split_right_column(right_bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Attempt to split right column into safety (top) and reagents (bottom).
    Falls back to 50/50 split if no dividing line is detected.
    """
    if right_bgr is None or right_bgr.size == 0:
        empty = np.full((10, 10, 3), 255, dtype=np.uint8)
        return empty, empty

    gray = cv2.cvtColor(right_bgr, cv2.COLOR_BGR2GRAY)
    h_mask, _ = _detect_lines_morph(gray)
    h_proj    = h_mask.sum(axis=1).astype(np.float32)
    h_ys      = _peak_positions(h_proj, min_val_frac=0.25)

    h = right_bgr.shape[0]
    # Find a horizontal divider roughly in the middle third
    mid_dividers = [y for y in h_ys if h * 0.30 < y < h * 0.70]
    div_y = mid_dividers[0] if mid_dividers else h // 2

    return right_bgr[:div_y, :], right_bgr[div_y:, :]

# ── main pipeline ──────────────────────────────────────────────────────────────

def run_pipeline(file_bytes: bytes, filename: str) -> dict[str, Any]:
    images = load_images(file_bytes, filename)
    if not images:
        return {"error": "Could not decode image/PDF"}

    # Process each page and collect results
    all_page_results: list[dict[str, Any]] = []
    all_words: list[dict[str, Any]] = []

    for page_idx, img_raw in enumerate(images):
        # 1. Geometric correction on the full image (colour)
        img = perspective_correct(img_raw)
        img = crop_margins(img)

        # 2. Detect table structure on the corrected colour image
        struct = detect_table_structure(img)
        header_y = struct["header_y"]
        div_x    = struct["div_x"]
        h_ys     = struct["h_ys"]

        # 3. Crop zones from the colour image (before binarisation)
        header_img   = img[:header_y, :]
        left_col_img = img[header_y:, :div_x]
        right_col_img= img[header_y:, div_x:]
        safety_img, reagents_img = split_right_column(right_col_img)

        # 4-6. OCR each zone sequentially
        # (parallel Tesseract on CPU-limited hosts is slower due to contention)
        header_text,   header_words   = ocr_zone(header_img,   700, False)
        substances_data               = process_substances_column(left_col_img)
        safety_text,   safety_words   = ocr_zone(safety_img,   300, False)
        reagents_text, reagents_words = ocr_zone(reagents_img, 300, False)

        all_words.extend(header_words + safety_words + reagents_words)

        # 7. Assemble page raw text from zones (avoids a slow second full-page OCR)
        left_raw_lines = "\n".join(
            r["raw_line"] for r in substances_data["rows"]
        )
        full_raw_text = "\n\n".join(filter(None, [
            header_text, left_raw_lines, safety_text, reagents_text
        ]))

        all_page_results.append({
            "page":             page_idx + 1,
            "raw_text":         full_raw_text,
            "header_text":      header_text,
            "substances_data":  substances_data,
            "safety_text":      safety_text,
            "reagents_text":    reagents_text,
            "struct":           {
                "header_y": header_y,
                "div_x":    div_x,
                "h_ys_count": len(h_ys),
            },
        })

    # ── Assemble output ──
    first = all_page_results[0]

    # Collect all substance rows across pages
    all_rows: list[dict[str, Any]] = []
    for pr in all_page_results:
        all_rows.extend(pr["substances_data"]["rows"])

    # Full raw text (all pages joined)
    combined_raw = "\n\n--- СТРАНИЦА ---\n\n".join(
        pr["raw_text"] for pr in all_page_results
    ) if len(all_page_results) > 1 else all_page_results[0]["raw_text"]
    combined_norm = normalize(combined_raw)

    return {
        "raw_text":        combined_raw,
        "normalized_text": combined_norm,
        "sections": {
            "header": {
                "raw_text": first["header_text"],
            },
            "left_column_substances": {
                "rows":              all_rows,
                "total_rows":        sum(pr["substances_data"]["total_rows"] for pr in all_page_results),
                "rows_with_formula": sum(pr["substances_data"]["rows_with_formula"] for pr in all_page_results),
            },
            "right_column_safety": {
                "raw_text": first["safety_text"],
            },
            "right_column_reagents": {
                "raw_text": first["reagents_text"],
            },
        },
        "found_formulas":        extract_formulas(combined_norm),
        "low_confidence_fragments": group_low_conf(all_words)[:40],
        "page_count":            len(all_page_results),
        "detection_debug": {
            "header_y": first["struct"]["header_y"],
            "div_x":    first["struct"]["div_x"],
            "h_lines_detected": first["struct"]["h_ys_count"],
        },
    }

# ── entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    try:
        payload    = json.loads(sys.stdin.read())
        file_bytes = base64.b64decode(payload["file_bytes_b64"])
        filename   = payload.get("filename", "upload.jpg")
        result     = run_pipeline(file_bytes, filename)
    except Exception as exc:
        import traceback
        result = {"error": str(exc), "traceback": traceback.format_exc()}

    print(json.dumps(result, ensure_ascii=False))
