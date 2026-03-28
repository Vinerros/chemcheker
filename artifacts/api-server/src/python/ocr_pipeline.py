#!/usr/bin/env python3
"""
OCR pipeline for chemistry lab reports.

Input  (stdin JSON): { "file_bytes_b64": "<base64>", "filename": "<name>" }
Output (stdout JSON):
  {
    "raw_text": "...",
    "normalized_text": "...",
    "sections": { "substances_description": "..." },
    "found_formulas": ["H2SO4", ...],
    "low_confidence_fragments": ["...", ...],
    "parsed_substances": [
      {
        "raw": "...",
        "formula": "AgNO3",
        "state": "твёрдое",
        "color": "белый",
        "meltingPointC": 212,
        "decompositionTempC": null,
        "boilingPointC": null,
        "solubility": "растворим в воде",
        "stability_notes": "гигроскопичный",
        "confidence": "high" | "low",
        "parse_note": "..."   // only on low
      }, ...
    ]
  }
"""

import sys
import json
import base64
import re
import io
from typing import Any

import numpy as np
import cv2
import fitz          # PyMuPDF
import pytesseract
from PIL import Image

# ── constants ──────────────────────────────────────────────────────────────────

TESSERACT_LANG   = "rus+eng"
TESSERACT_CONFIG = "--psm 6 --oem 1"
LOW_CONF_THRESHOLD = 50          # words below this are "low confidence"

# ── chemical normalisation rules ───────────────────────────────────────────────

# Applied to raw OCR text to fix digit/letter confusions in formula context.
# Order matters: more specific rules first.
FORMULA_FIXES: list[tuple[str, str]] = [
    # Specific common formula mistakes
    (r'AgN[O0]3',          'AgNO3'),
    (r'H2S[O0]4',          'H2SO4'),
    (r'H2S[O0]3',          'H2SO3'),
    (r'Na2S[O0]4',         'Na2SO4'),
    (r'Na2S[O0]3',         'Na2SO3'),
    (r'FeS[O0]4',          'FeSO4'),
    (r'Fe2[(\s]*S[O0]4[)]*3', 'Fe2(SO4)3'),
    (r'CuS[O0]4',          'CuSO4'),
    (r'K2S[O0]4',          'K2SO4'),
    (r'MgS[O0]4',          'MgSO4'),
    (r'BaS[O0]4',          'BaSO4'),
    (r'ZnS[O0]4',          'ZnSO4'),
    (r'Al2[(\s]*S[O0]4[)]*3', 'Al2(SO4)3'),
    (r'\bPBI2\b',          'PbI2'),
    (r'\bPbI\b',           'PbI2'),
    # Hydrates: "CrCl3 6H2O" → "CrCl3·6H2O"
    (r'([A-Za-z0-9\(\)\[\]]+)\s+(\d+H2O)\b', r'\1·\2'),
    (r'([A-Za-z0-9\(\)\[\]]+)[·•\*](\d+H2O)\b', r'\1·\2'),
    # Bracket spacing: "K3 [Fe(CN)6]" → "K3[Fe(CN)6]"
    (r'K3\s*\[Fe\(CN\)6\]',  'K3[Fe(CN)6]'),
    (r'K4\s*\[Fe\(CN\)6\]',  'K4[Fe(CN)6]'),
    (r'(\w)\s+\[',           r'\1['),
    (r'\]\s+(\w)',           r']\1'),
    # Generic: letter followed by 0 where O is expected (within known element sequences)
    (r'([BCNOFPSKMV])0(\d)',  r'\g<1>O\2'),
    (r'(\d)0([A-Z])',         r'\g<1>O\2'),
]

# Russian abbreviations found in lab report tables.
# Patterns use (?:\.|\b) at the end so the dot (if present) is consumed.
TEXT_NORMALIZATION: list[tuple[str, str]] = [
    (r'\bтв(?:\.|\b)',                         'твёрдое'),
    (r'\bжидк(?:\.|\b)',                        'жидкость'),
    (r'\bж(?:\.)?\s+в(?=\s)',                   'жидкость в'),
    (r'\bгаз(?:\.|\b)',                         'газ'),
    (r'\bб[\s/]?ц(?:\.|\b)',                   'бесцветный'),
    (r'\bоч(?:\.)?\s*хор(?:\.)?\s*раств(?:\.|\b)', 'очень хорошо растворимый'),
    (r'\bмал(?:\.)?\s*раств(?:\.|\b)',          'малорастворимый'),
    (r'\bхор(?:\.)?\s*раств(?:\.|\b)',          'хорошо растворимый'),
    (r'\bнераств(?:\.|\b)',                     'нерастворимый'),
    (r'\bраств(?:\.|\b)',                       'растворимый'),
    (r'\bгигр(?:\.|\b)',                        'гигроскопичный'),
    (r'\bразл(?:\.|\b)',                        'разлагается'),
    (r'\bвозг(?:\.|\b)',                        'возгоняется'),
    (r'\bуст(?:\.|\b)',                         'устойчив'),
]

# ── formula pattern ────────────────────────────────────────────────────────────

# Captures reasonable chemical formula tokens including brackets and hydrates
_FORMULA_RE = re.compile(
    r'\b'
    r'(?:[A-Z][a-z]?\d*){1,}'            # one or more element groups
    r'(?:\([A-Za-z0-9]+\)\d*)*'          # optional bracketed sub-groups
    r'(?:\[[A-Za-z0-9\(\)]+\]\d*)*'      # optional square-bracketed sub-groups
    r'(?:[·]\d*H2O)?'                     # optional hydrate
    r'\b'
)

# ── image helpers ──────────────────────────────────────────────────────────────

def load_images(data: bytes, filename: str) -> list[np.ndarray]:
    """Convert PDF or image bytes → list of BGR numpy arrays."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    images: list[np.ndarray] = []

    if ext == "pdf":
        doc = fitz.open(stream=data, filetype="pdf")
        for page in doc:
            mat = fitz.Matrix(300 / 72, 300 / 72)   # render at 300 DPI
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, 3
            )
            images.append(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        doc.close()
    else:
        nparr = np.frombuffer(data, dtype=np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is not None:
            images.append(img)
        else:
            pil = Image.open(io.BytesIO(data)).convert("RGB")
            images.append(cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR))

    return images


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """Return 4 points ordered: top-left, top-right, bottom-right, bottom-left."""
    rect = np.zeros((4, 2), dtype="float32")
    s    = pts.sum(axis=1)
    diff = np.diff(pts, axis=1)
    rect[0] = pts[np.argmin(s)]      # top-left
    rect[2] = pts[np.argmax(s)]      # bottom-right
    rect[1] = pts[np.argmin(diff)]   # top-right
    rect[3] = pts[np.argmax(diff)]   # bottom-left
    return rect


def perspective_correct(img: np.ndarray) -> np.ndarray:
    """Detect document outline and unwarp. Returns original if detection fails."""
    gray  = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur  = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)

    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cnts    = sorted(cnts, key=cv2.contourArea, reverse=True)[:8]
    img_area = img.shape[0] * img.shape[1]

    doc_pts = None
    for c in cnts:
        peri  = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4 and cv2.contourArea(c) > 0.25 * img_area:
            doc_pts = approx.reshape(4, 2).astype("float32")
            break

    if doc_pts is None:
        return img

    rect = _order_corners(doc_pts)
    tl, tr, br, bl = rect
    w = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    h = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))

    if w < 100 or h < 100:
        return img

    dst = np.array([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]], dtype="float32")
    M   = cv2.getPerspectiveTransform(rect, dst)
    return cv2.warpPerspective(img, M, (w, h))


def crop_margins(img: np.ndarray, frac: float = 0.015) -> np.ndarray:
    """Remove thin border that often contains scanning artifacts."""
    h, w = img.shape[:2]
    my, mx = int(h * frac), int(w * frac)
    return img[my: h - my, mx: w - mx]


def preprocess(img: np.ndarray) -> np.ndarray:
    """Full preprocessing: perspective → margin crop → grayscale → enhance → binarize."""
    img  = perspective_correct(img)
    img  = crop_margins(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Upscale small images for better Tesseract accuracy
    h, w = gray.shape
    if w < 1600:
        scale = 1600 / w
        gray  = cv2.resize(gray, (int(w * scale), int(h * scale)),
                           interpolation=cv2.INTER_CUBIC)

    # Denoise
    gray = cv2.fastNlMeansDenoising(gray, h=12, templateWindowSize=7, searchWindowSize=21)

    # CLAHE contrast
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray  = clahe.apply(gray)

    # Adaptive binarization
    binary = cv2.adaptiveThreshold(
        gray, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY,
        blockSize=35, C=11,
    )

    # Morphological close to reconnect broken strokes
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 1))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    return binary

# ── OCR ────────────────────────────────────────────────────────────────────────

def run_tesseract(img: np.ndarray) -> tuple[str, list[dict[str, Any]]]:
    """Return (full_text, word_data_list) from Tesseract."""
    pil  = Image.fromarray(img)
    text = pytesseract.image_to_string(pil, lang=TESSERACT_LANG, config=TESSERACT_CONFIG)
    data = pytesseract.image_to_data(
        pil, lang=TESSERACT_LANG, config=TESSERACT_CONFIG,
        output_type=pytesseract.Output.DICT,
    )
    words = [
        {"word": w, "conf": int(c)}
        for w, c in zip(data["text"], data["conf"])
        if str(w).strip() and int(c) >= 0
    ]
    return text, words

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
    """Return unique chemical formula tokens found in text."""
    candidates = _FORMULA_RE.findall(text)
    seen: set[str] = set()
    result: list[str] = []
    for c in candidates:
        c = c.strip()
        if len(c) < 3 or not c[0].isupper():
            continue
        # Must have at least one digit or bracket to count as a formula
        if not re.search(r"\d|\(|\[", c):
            continue
        # Reject bare "X2", "K2", etc. — need at least 2 distinct characters before digits
        if re.fullmatch(r"[A-Z][a-z]?\d+", c) and not re.search(r"[A-Z][a-z][A-Z]|\(|\[", c):
            # Single-element tokens only if they look like real formula stubs (≥3 chars)
            if len(c) < 4:
                continue
        if c not in seen:
            seen.add(c)
            result.append(c)
    return result

# ── block detection ────────────────────────────────────────────────────────────

_SECTION_STARTS = [
    r"описани[еяи]\s+вещест",
    r"физическ\w+\s+свойств",
    r"характеристик\w+\s+реагент",
    r"свойства\s+вещест",
    r"описани[еяи]\s+реагент",
    r"наблюдаемые\s+свойств",
]
_SECTION_ENDS = [
    r"техник[аи]\s+безопасност",
    r"порядок\s+работ",
    r"ход\s+работ",
    r"реакти[вы]\s*$",
    r"оборудовани[ея]",
    r"вывод",
    r"заключени",
]


def find_section(text: str, starts: list[str], ends: list[str]) -> str:
    """Extract block between matching start header and next end header."""
    lines  = text.split("\n")
    start_idx: int | None = None

    for i, line in enumerate(lines):
        for h in starts:
            if re.search(h, line, re.IGNORECASE):
                start_idx = i
                break
        if start_idx is not None:
            break

    if start_idx is None:
        return ""

    end_idx = len(lines)
    for i in range(start_idx + 1, len(lines)):
        for e in ends:
            if re.search(e, lines[i], re.IGNORECASE):
                end_idx = i
                break
        if end_idx != len(lines):
            break

    return "\n".join(lines[start_idx + 1 : end_idx]).strip()

# ── row parser ─────────────────────────────────────────────────────────────────

_COLOR_WORDS = [
    "бесцветн",
    "белый", "белая", "белое", "белые",
    "чёрный", "чёрная", "чёрное", "черный",
    "жёлтый", "жёлтая", "желтый",
    "голубой", "голубая",
    "синий", "синяя",
    "красный", "красная",
    "зелён", "зеленый",
    "оранжевый", "оранжевая",
    "фиолетовый",
    "розовый", "розовая",
    "бурый", "бурая",
    "серый", "серая",
    "коричневый",
    "кремовый",
    "серебристый",
    "светло-зелён",
    "тёмно-фиолетов",
    "красно-бурый", "красно-бурая",
    "зеленовато-белый",
    "светло-жёлт",
    "кирпично-красн",
]

_STATE_MAP: dict[str, str] = {
    "твёрдое": "твёрдое",
    "твёрдый": "твёрдое",
    "твердое": "твёрдое",
    "твердый": "твёрдое",
    "жидкость": "жидкость",
    "жидкое": "жидкость",
    "жидкий": "жидкость",
    "газ": "газ",
    "газообразный": "газ",
}

_FORMULA_TOKEN = re.compile(
    r"(?:[A-Z][a-z]?\d*){1,}"
    r"(?:\([A-Za-z0-9]+\)\d*)*"
    r"(?:\[[A-Za-z0-9\(\)]+\]\d*)*"
    r"(?:[·]\d*H2O)?"
)


def _parse_temperature(text: str, keywords: list[str]) -> float | None:
    for kw in keywords:
        m = re.search(
            kw + r"\s*[=:≈~\-–—]?\s*(-?\d{1,4}(?:[.,]\d+)?)\s*°?\s*[CcСс]?",
            text, re.IGNORECASE,
        )
        if m:
            return float(m.group(1).replace(",", "."))
    return None


def parse_row(raw: str) -> dict[str, Any]:
    """Parse a single table row into structured chemical property fields."""
    row = raw.strip()
    if not row:
        return {}

    result: dict[str, Any] = {"raw": row, "confidence": "high"}
    normed = normalize_formulas(row)
    cells  = re.split(r"\||\t| {3,}", normed)
    cells  = [c.strip() for c in cells if c.strip()]

    # ── formula ──
    # Try first cell, or find inline
    formula_found = None
    for cell in cells[:2]:
        m = _FORMULA_TOKEN.search(cell)
        if m and re.search(r"\d|\(|\[", m.group()):
            formula_found = m.group()
            break
    if not formula_found:
        m = _FORMULA_TOKEN.search(normed)
        if m and re.search(r"\d|\(|\[", m.group()):
            formula_found = m.group()
    if formula_found:
        result["formula"] = formula_found

    # ── state ──
    for word, canonical in _STATE_MAP.items():
        if re.search(r"\b" + re.escape(word) + r"\b", normed, re.IGNORECASE):
            result["state"] = canonical
            break

    # ── color ──
    for word in _COLOR_WORDS:
        if re.search(r"\b" + re.escape(word), normed, re.IGNORECASE):
            result["color"] = word
            break

    # ── temperatures ──
    tpl = _parse_temperature(normed, [r"[ТT]\s*пл", r"tпл", r"пл\.?\s*т\.?", r"mp\.?"])
    if tpl is not None:
        result["meltingPointC"] = tpl

    trazl = _parse_temperature(normed, [r"[ТT]\s*разл", r"tразл", r"разл\.?\s*т\.?", r"dec\.?"])
    if trazl is not None:
        result["decompositionTempC"] = trazl

    tkip = _parse_temperature(normed, [r"[ТT]\s*кип", r"tкип", r"кип\.?\s*т\.?", r"bp\.?"])
    if tkip is not None:
        result["boilingPointC"] = tkip

    # ── solubility ──
    sol_m = re.search(
        r"\b(очень\s+хорошо\s+раств\w*|хорошо\s+раств\w*|мало\s*раств\w*|"
        r"практически\s+нераств\w*|нераств\w*|раств\w+\s+в\s+воде|"
        r"смешивается\s+с\s+водой|растворим\w*)\b",
        normed, re.IGNORECASE,
    )
    if sol_m:
        result["solubility"] = sol_m.group(0).strip()

    # ── stability notes ──
    stab_m = re.search(
        r"\b(гигр\w+|светочувствительн\w+|реагирует\s+с\s+воздух\w*|"
        r"разлагается\s+на\s+свету|устойчив\w*|нестойк\w+|"
        r"возгоняется|сильно\s+гигроскоп\w+)\b",
        normed, re.IGNORECASE,
    )
    if stab_m:
        result["stability_notes"] = stab_m.group(0).strip()

    # ── confidence ──
    if "formula" not in result:
        result["confidence"] = "low"
        result["parse_note"] = "formula not identified"

    return result


def parse_substances_block(block_text: str) -> list[dict[str, Any]]:
    """Parse the substances block into a list of per-substance records."""
    lines = [l.strip() for l in block_text.split("\n") if l.strip()]
    results: list[dict[str, Any]] = []

    header_re = re.compile(
        r"\b(формул|вещество|описание|растворим|температур|агрег|состояни|свойство)\b",
        re.IGNORECASE,
    )

    for line in lines:
        if header_re.search(line) and len(line) < 80:
            continue          # skip table-header rows
        if len(line) < 4:
            continue          # skip stray single characters
        parsed = parse_row(line)
        if parsed:
            results.append(parsed)

    return results

# ── low-confidence grouping ────────────────────────────────────────────────────

def group_low_conf(words: list[dict[str, Any]]) -> list[str]:
    """Group consecutive low-confidence words into fragments."""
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

# ── main pipeline ──────────────────────────────────────────────────────────────

def run_pipeline(file_bytes: bytes, filename: str) -> dict[str, Any]:
    images = load_images(file_bytes, filename)
    if not images:
        return {"error": "Could not decode image/PDF"}

    raw_parts: list[str] = []
    all_words: list[dict[str, Any]] = []

    for img in images:
        processed = preprocess(img)
        text, words = run_tesseract(processed)
        raw_parts.append(text)
        all_words.extend(words)

    raw_text = (
        "\n\n--- СТРАНИЦА ---\n\n".join(raw_parts)
        if len(raw_parts) > 1
        else raw_parts[0]
    )
    normalized_text = normalize(raw_text)

    # Section extraction
    sub_section = find_section(normalized_text, _SECTION_STARTS, _SECTION_ENDS)
    # Fallback: use full text if no header found
    parse_target = sub_section if sub_section else normalized_text

    return {
        "raw_text":              raw_text,
        "normalized_text":       normalized_text,
        "sections": {
            "substances_description": sub_section,
        },
        "found_formulas":        extract_formulas(normalized_text),
        "low_confidence_fragments": group_low_conf(all_words)[:40],
        "parsed_substances":     parse_substances_block(parse_target),
    }

# ── entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    try:
        payload      = json.loads(sys.stdin.read())
        file_bytes   = base64.b64decode(payload["file_bytes_b64"])
        filename     = payload.get("filename", "upload.jpg")
        result       = run_pipeline(file_bytes, filename)
    except Exception as exc:
        import traceback
        result = {"error": str(exc), "traceback": traceback.format_exc()}

    print(json.dumps(result, ensure_ascii=False))
