#!/usr/bin/env python3
"""
Analytical Chemistry Lab Report Checker
Parses and checks lab reports for correctness of:
- Reference data (melting points, colors, formulas)
- Chemical equations (balancing)
- Calculations (arithmetic)
- Originality (cosine similarity vs templates)
"""

import sys
import json
import re
import os
import io
import math
from collections import Counter

# ── reference database ──────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(SCRIPT_DIR, "reference_db.json"), "r", encoding="utf-8") as f:
    REF_DB = json.load(f)

def _normalise_substance(item):
    """
    Normalise a substance dict so downstream code always sees the same field names,
    regardless of which DB schema version was loaded.

    Handles two schemas:
      v1 (30-substance): name, name_en, color (str), solubility (str),
                         meltingPoint, boilingPoint, molarMass
      v2 (104-substance): name_ru, aliases (list), color (list), solubility (list),
                          category, state, hazard, notes  — no physical constants
    """
    out = dict(item)   # shallow copy – do not mutate original

    # Canonical name: prefer explicit 'name', fall back to 'name_ru'
    if "name" not in out:
        out["name"] = out.get("name_ru", "")
    if "name_en" not in out:
        out["name_en"] = ""

    # color: normalise list → comma-joined string
    color = out.get("color")
    if isinstance(color, list):
        out["color"] = ", ".join(color)

    # solubility: normalise list → first entry (most informative)
    sol = out.get("solubility")
    if isinstance(sol, list):
        out["solubility"] = sol[0] if sol else ""

    # Physical constants – may be absent in v2 schema; checker handles None
    for field in ("meltingPoint", "boilingPoint", "molarMass"):
        out.setdefault(field, None)

    # New extended fields – provide defaults so downstream code can rely on them
    out.setdefault("meltingPointC", None)
    out.setdefault("decompositionTempC", None)
    out.setdefault("stability", {
        "air": "unknown", "light": "unknown", "moisture": "unknown", "notes": ""
    })
    out.setdefault("solubilityWater", {
        "value": None, "units": "g/100 mL", "temperatureC": 20, "qualitative": ""
    })
    out.setdefault("solubilityCode", "unknown")
    out.setdefault("colorNotes", "")

    # Effective solubility: prefer quantitative solubilityWater if populated
    sw = out["solubilityWater"]
    if sw.get("value") is not None:
        out["solubility_effective"] = f'{sw["value"]} {sw["units"]} at {sw["temperatureC"]}°C'
    elif sw.get("qualitative"):
        out["solubility_effective"] = sw["qualitative"]
    else:
        out["solubility_effective"] = out.get("solubility") or ""

    # _color_list: preserved list of accepted color tokens for matching
    raw_color = out.get("color", "")
    if isinstance(raw_color, list):
        out["_color_list"] = [c.strip().lower() for c in raw_color if c.strip()]
    else:
        out["_color_list"] = [c.strip().lower() for c in raw_color.split(",") if c.strip()]

    return out


def get_substances_index():
    """
    Build a three-way lookup index from the reference DB.
    Returns:
      raw             – list of normalised substance dicts
      by_formula      – exact formula → normalised substance
      by_alias        – lowercase alias/name → normalised substance
      ocr_aliases_global – OCR garble → correct string (applied during text cleanup)
    """
    raw_substances = REF_DB["substances"]
    substances = [_normalise_substance(s) for s in raw_substances]

    by_formula = {}
    by_alias = {}

    for item in substances:
        formula = item["formula"].strip()
        by_formula[formula] = item

        # formula itself (case-insensitive)
        by_alias[formula.lower()] = item

        # explicit aliases list (present in both schemas)
        for alias in item.get("aliases", []):
            by_alias[alias.strip().lower()] = item

        # Russian and English names
        for key in ("name", "name_ru", "name_en"):
            val = item.get(key, "")
            if val:
                by_alias[val.strip().lower()] = item

    return {
        "raw": substances,
        "by_formula": by_formula,
        "by_alias": by_alias,
        "ocr_aliases_global": REF_DB.get("ocr_aliases_global", {}),
    }

_IDX = get_substances_index()
SUBSTANCES_BY_FORMULA = _IDX["by_formula"]
SUBSTANCES_BY_ALIAS   = _IDX["by_alias"]
OCR_ALIASES_GLOBAL    = _IDX["ocr_aliases_global"]

TEMPLATE_REPORTS = REF_DB.get("template_reports", [])

# ── reaction templates ────────────────────────────────────────────────────────

def load_reaction_templates() -> list:
    """
    Load reaction templates from reaction_templates.json (same directory as checker.py).
    Returns a list of template dicts.  Never raises — returns [] on failure.
    """
    path = os.path.join(SCRIPT_DIR, "reaction_templates.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("reactions", [])
    except Exception as exc:
        # Non-fatal: template matching will simply return no matches
        print(f"[checker] Warning: could not load reaction_templates.json: {exc}", file=sys.stderr)
        return []

REACTION_TEMPLATES: list = load_reaction_templates()

# ── document parsing ─────────────────────────────────────────────────────────

def extract_text_from_docx(file_bytes):
    """Extract text from a docx file."""
    try:
        from docx import Document
        doc = Document(io.BytesIO(file_bytes))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n".join(paragraphs)
    except Exception as e:
        return f"[DOCX parse error: {e}]"

def extract_text_from_pdf(file_bytes):
    """Extract text from a PDF file."""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        pages = []
        for page in doc:
            text = page.get_text()
            # If page has almost no text, try OCR on the rendered page image
            if len(text.strip()) < 50:
                pix = page.get_pixmap(dpi=200)
                img_bytes = pix.tobytes("png")
                ocr_text = extract_text_from_image(img_bytes, lang="rus+eng")
                if ocr_text:
                    text = ocr_text
            pages.append(text)
        doc.close()
        return "\n".join(pages)
    except Exception as e:
        return f"[PDF parse error: {e}]"

# IMAGE EXTENSIONS
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".gif"}

TARGET_OCR_LONG_SIDE = 1800  # px — good balance of accuracy vs speed

def _resize_for_ocr(gray_arr):
    """Resize so the longest side is TARGET_OCR_LONG_SIDE px (upscale small, downsample large)."""
    import cv2
    h, w = gray_arr.shape
    long = max(h, w)
    if long == TARGET_OCR_LONG_SIDE:
        return gray_arr
    scale = TARGET_OCR_LONG_SIDE / long
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    return cv2.resize(gray_arr, None, fx=scale, fy=scale, interpolation=interp)

def _ocr_score(text):
    """Count meaningful non-space characters — used to rank OCR results."""
    return len(text.replace("\n", "").replace(" ", ""))

def extract_text_from_image(image_bytes, lang="rus+eng"):
    """
    Extract text using Tesseract OCR with 3 lightweight preprocessing variants.
    Picks the variant that yields the most characters. Fast enough for web use.
    """
    try:
        import pytesseract
        import numpy as np
        import cv2
        from PIL import Image

        # ── Decode ─────────────────────────────────────────────────────────
        nparr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            img = np.array(pil_img)
            img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)

        # ── Prepare grayscale base ──────────────────────────────────────────
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if len(img.shape) == 3 else img.copy()
        gray = _resize_for_ocr(gray)

        # ── Build 3 variants ───────────────────────────────────────────────
        variants = []

        # V1: plain grayscale — works well for most printed text & good photos
        variants.append(Image.fromarray(gray))

        # V2: CLAHE — fixes uneven phone-photo lighting
        try:
            clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
            variants.append(Image.fromarray(clahe.apply(gray)))
        except Exception:
            pass

        # V3: adaptive threshold — best for handwriting on white paper
        try:
            blurred = cv2.GaussianBlur(gray, (3, 3), 0)
            thresh = cv2.adaptiveThreshold(
                blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY, 51, 15
            )
            variants.append(Image.fromarray(thresh))
        except Exception:
            pass

        # ── Run OCR: oem 1 (LSTM, fast) + PSM 3 (auto) on each variant ────
        # oem 1 = LSTM only: ~2x faster than oem 3, generally better for
        # mixed Cyrillic/Latin chemistry text.
        cfg = "--oem 1 --psm 3"
        best_text = ""
        best_score = -1

        for v in variants:
            try:
                t = pytesseract.image_to_string(v, lang=lang, config=cfg).strip()
                sc = _ocr_score(t)
                if sc > best_score:
                    best_score = sc
                    best_text = t
            except Exception:
                continue

        # ── Fallback: PSM 6 (uniform block) if result is still poor ────────
        if best_score < 60:
            cfg6 = "--oem 1 --psm 6"
            for v in variants[:2]:  # only top 2 to keep it fast
                try:
                    t = pytesseract.image_to_string(v, lang=lang, config=cfg6).strip()
                    sc = _ocr_score(t)
                    if sc > best_score:
                        best_score = sc
                        best_text = t
                except Exception:
                    continue

        return clean_ocr_text(best_text)

    except Exception as e:
        return f"[OCR error: {e}]"

def clean_ocr_text(text):
    """
    Clean common Tesseract OCR errors in Russian/chemistry text.
    Pass 1: apply exact string substitutions from OCR_ALIASES_GLOBAL (database-driven).
    Pass 2: apply structural regex fixes for Cyrillic/Latin confusion.
    """
    if not text:
        return text

    # Pass 1 – database-driven exact replacements (longest match first to avoid collisions)
    for garble, correct in sorted(OCR_ALIASES_GLOBAL.items(), key=lambda x: -len(x[0])):
        if garble in text:
            text = text.replace(garble, correct)

    # Pass 2 – regex structural fixes
    regex_fixes = [
        (r'AgNQ(\d)', r'AgNO\1'),                            # AgNQ3 → AgNO3
        (r'\bN[aA]C[lL1]\b', 'NaCl'),                       # NaCL, NacL → NaCl
        (r'\bCuS[O0]4\b', 'CuSO4'),                         # CuS04 → CuSO4
        (r'\bH2S[O0]4\b', 'H2SO4'),                         # H2S04 → H2SO4
        (r'\bNa[O0]H\b', 'NaOH'),                           # Na0H → NaOH
        (r'([A-Za-z])([О])([A-Za-z\d])', r'\g<1>O\3'),      # Cyrillic О between Latin chars
        (r'(?<![<\-])(?<!\-)->', '→'),                      # -> → →
        (r'—>', '→'),                                        # —> → →
    ]
    for pattern, replacement in regex_fixes:
        text = re.sub(pattern, replacement, text)

    # Remove spurious isolated single uppercase letters Tesseract hallucinates
    text = re.sub(r'(?<!\S)[X](?!\S)', '', text)

    return text

def parse_document(file_bytes, filename):
    """Parse a document and return its text content."""
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".docx":
        return extract_text_from_docx(file_bytes)
    elif ext == ".pdf":
        return extract_text_from_pdf(file_bytes)
    elif ext in IMAGE_EXTENSIONS:
        return extract_text_from_image(file_bytes)
    else:
        try:
            return file_bytes.decode("utf-8", errors="replace")
        except:
            return ""

# ── data extraction ──────────────────────────────────────────────────────────

FORMULA_PATTERN = re.compile(
    r'\b([A-Z][a-z]?\d*(?:[A-Z][a-z]?\d*)*(?:\([A-Z][a-z]?\d*(?:[A-Z][a-z]?\d*)*\)\d*)*)\b'
)

EQUATION_PATTERN = re.compile(
    r'([A-Z][^\n]*?(?:→|->|=|⟶)[^\n]*[A-Z][^\n]*)',
    re.MULTILINE
)

MELTING_POINT_PATTERN = re.compile(
    r'(?:температура\s+плавления|т\.?пл\.?|mp|m\.p\.|melting\s+point)[^\d\-]*([+-]?\d+(?:[.,]\d+)?)\s*°?[Cc]?',
    re.IGNORECASE
)

BOILING_POINT_PATTERN = re.compile(
    r'(?:температура\s+кипения|т\.?кип\.?|bp|b\.p\.|boiling\s+point)[^\d\-]*([+-]?\d+(?:[.,]\d+)?)\s*°?[Cc]?',
    re.IGNORECASE
)

# Captures the first colour-adjective word that appears after a colour keyword.
# Allows up to 30 characters of arbitrary text between the keyword and the
# adjective so that constructs like "Цвет осадка: зелёный" are handled.
# Only an adjective-like ending (ый/ой/ий/ая/ое/ые/ую/ём/ом/ым/им + variants)
# or a compound prefix (ярко-, светло-, тёмно-, etc.) is captured, so
# non-colour nouns such as "раствора" or "осадка" are rejected.
COLOR_PATTERN = re.compile(
    r'(?:цвет|color|colour|окраска|окрашен)'
    r'.{0,40}?'   # non-greedy gap — skips "осадка: ", ": ", etc.
    r'('
      r'(?:ярко|светло|тёмно|темно|бледно|синевато|зеленовато'
        r'|красновато|буровато|фиолетово|серебристо)\-?[а-яёА-ЯЁ]+'
      r'|[а-яёА-ЯЁ]{3,}(?:ый|ой|ий|ая|ое|ые|ую|ём|ом|ым|им|ыми|ими)'
    r')',
    re.IGNORECASE,
)

CONCENTRATION_PATTERN = re.compile(
    r'[Cc]\s*=\s*([\d.,]+(?:\s*/\s*[\d.,]+)?)\s*(?:моль/л|M|mol/L|г/л|g/L)?',
    re.IGNORECASE
)

CALC_PATTERN = re.compile(
    r'([Cc]|[Mm]|[Nn]|[Vv]|[Ww])\s*=\s*([\d.,]+\s*[*/÷×]\s*[\d.,]+(?:\s*[*/÷×]\s*[\d.,]+)*)',
    re.IGNORECASE
)

def extract_data(text):
    """Extract all relevant data from report text."""
    substances = []
    equations = []
    calculations = []

    # Collect melting points and colors from the full text (reused below per substance)
    mp_matches_text  = MELTING_POINT_PATTERN.findall(text)
    color_matches_text = COLOR_PATTERN.findall(text)

    seen_formulas = set()
    substance_blocks = []

    def _add_substance(data):
        formula = data["formula"]
        if formula in seen_formulas:
            return
        seen_formulas.add(formula)
        block = {"name": data["name"], "formula": formula, "properties": {}}
        if mp_matches_text:
            block["properties"]["температура плавления"] = mp_matches_text[0].replace(",", ".")
        if color_matches_text:
            block["properties"]["цвет"] = color_matches_text[0].strip()
        substance_blocks.append(block)

    # Pass 1: exact formula match in text (case-sensitive – formulas are case-sensitive)
    for formula, data in SUBSTANCES_BY_FORMULA.items():
        if formula in text:
            _add_substance(data)

    # Pass 2: alias / name match (case-insensitive) – catches Russian names, OCR garbles, etc.
    text_lower = text.lower()
    for alias, data in SUBSTANCES_BY_ALIAS.items():
        if alias and alias in text_lower:
            _add_substance(data)

    substances = substance_blocks[:20]  # cap to 20

    # Extract equations
    eq_matches = EQUATION_PATTERN.findall(text)
    for eq in eq_matches:
        eq_clean = eq.strip()
        if len(eq_clean) > 5 and len(eq_clean) < 200:
            equations.append(eq_clean)

    # Extract calculations
    calc_matches = CALC_PATTERN.finditer(text)
    for m in calc_matches:
        formula_part = m.group(0)
        result_match = re.search(r'=\s*([\d.,]+)', formula_part)
        result = result_match.group(1) if result_match else "?"
        context_start = max(0, m.start() - 50)
        context_end = min(len(text), m.end() + 50)
        context = text[context_start:context_end].replace("\n", " ").strip()
        calculations.append({"formula": formula_part.strip(), "result": result, "context": context})

    return {
        "substances": substances,
        "equations": equations[:20],
        "calculations": calculations[:20],
        "text": text[:5000]
    }

# ── reference data checker ────────────────────────────────────────────────────

def check_reference_data(text, extracted):
    """Check reference data against the database."""
    issues = []

    # Parse melting points from text
    mp_matches = list(MELTING_POINT_PATTERN.finditer(text))
    bp_matches = list(BOILING_POINT_PATTERN.finditer(text))

    for substance in extracted["substances"]:
        formula = substance.get("formula", "")
        if not formula or formula not in SUBSTANCES_BY_FORMULA:
            continue
        ref = SUBSTANCES_BY_FORMULA[formula]

        # Check melting point mentions near substance name
        # Look for pattern: substance name followed by melting point within 300 chars
        substance_positions = [m.start() for m in re.finditer(re.escape(formula), text)]

        # Check meltingPointC (new field) — primary melting-point check
        for pos in substance_positions:
            nearby_text = text[max(0, pos-50):pos+300]
            mp_in_nearby = MELTING_POINT_PATTERN.findall(nearby_text)
            for mp_str in mp_in_nearby:
                try:
                    mp_val = float(mp_str.replace(",", "."))
                    ref_mpc = ref.get("meltingPointC")
                    ref_dt  = ref.get("decompositionTempC")
                    if ref_mpc is not None:
                        diff = abs(mp_val - ref_mpc)
                        tol  = max(5, abs(ref_mpc) * 0.05)
                        if diff > tol:
                            issues.append({
                                "severity": "error",
                                "category": "reference_data",
                                "message": f"Неверная температура плавления для {formula}",
                                "detail": f"Найдено: {mp_val}°C, ожидается: {ref_mpc}°C",
                                "found": f"{mp_val}°C",
                                "expected": f"{ref_mpc}°C",
                            })
                        else:
                            issues.append({
                                "severity": "ok",
                                "category": "reference_data",
                                "message": f"Температура плавления {formula} указана верно",
                                "detail": f"{mp_val}°C (справочник: {ref_mpc}°C)",
                                "found": f"{mp_val}°C",
                                "expected": f"{ref_mpc}°C",
                            })
                    elif ref_dt is not None:
                        # Substance decomposes — student may have written decomposition temp
                        issues.append({
                            "severity": "warning",
                            "category": "reference_data",
                            "message": f"{formula} разлагается, а не плавится",
                            "detail": (f"Вещество не имеет точки плавления. "
                                       f"Температура разложения: {ref_dt}°C. "
                                       f"Найдено в тексте: {mp_val}°C."),
                            "found": f"{mp_val}°C",
                            "expected": f"Tразл = {ref_dt}°C",
                        })
                except ValueError:
                    pass

        # Check color mentions near formula
        color_in_nearby_matches = []
        for pos in substance_positions:
            nearby_text = text[max(0, pos-50):pos+200]
            color_found = COLOR_PATTERN.findall(nearby_text)
            color_in_nearby_matches.extend(color_found)

        if color_in_nearby_matches:
            color_list   = ref.get("_color_list", [])
            color_notes  = ref.get("colorNotes", "")
            ref_color_display = ref.get("color", "")

            def _color_matched(found_lower: str, ac: str) -> bool:
                """
                Check colour match with three strategies:
                1. Exact substring (found in accepted or accepted in found)
                2. Russian stem match: share ≥5-char prefix (handles case endings)
                3. Multi-word found: any individual token matches accepted
                """
                ac = ac.strip().lower()
                if not ac or not found_lower:
                    return False
                # 1. Substring
                if found_lower in ac or ac in found_lower:
                    return True
                # 2. Stem (≥5 chars)
                stem_len = min(5, len(found_lower), len(ac))
                if stem_len >= 4 and found_lower[:stem_len] == ac[:stem_len]:
                    return True
                # 3. Multi-word: split found colour and check each token
                tokens = found_lower.replace('-', ' ').split()
                for tok in tokens:
                    stem_len = min(5, len(tok), len(ac))
                    if stem_len >= 4 and tok[:stem_len] == ac[:stem_len]:
                        return True
                    if tok in ac or ac in tok:
                        return True
                return False

            for color in color_in_nearby_matches:
                color_lower = color.strip().lower()
                # Match: found color appears as substring of ANY accepted color, or vice-versa
                matched = any(
                    _color_matched(color_lower, ac)
                    for ac in color_list
                ) if color_list else (color_lower in ref_color_display.lower())

                if not matched:
                    detail = (f"Найдено: '{color.strip()}', "
                              f"ожидается: '{ref_color_display}'")
                    if color_notes:
                        detail += f". Пояснение: {color_notes}"
                    issues.append({
                        "severity": "warning",
                        "category": "reference_data",
                        "message": f"Возможно неверный цвет для {formula}",
                        "detail": detail,
                        "found": color.strip(),
                        "expected": ref_color_display,
                    })
                elif color_notes:
                    # Color is acceptable but form-dependent — add informative note
                    issues.append({
                        "severity": "ok",
                        "category": "reference_data",
                        "message": f"Цвет {formula} указан верно",
                        "detail": f"'{color.strip()}' — допустимый цвет. {color_notes}",
                        "found": color.strip(),
                        "expected": ref_color_display,
                    })

    # General check: if no substance data found, report it
    if not extracted["substances"]:
        issues.append({
            "severity": "warning",
            "category": "reference_data",
            "message": "Не удалось найти упоминания известных химических веществ в тексте",
            "detail": "Проверьте, что в отчёте указаны формулы или названия веществ",
            "found": None,
            "expected": None
        })
    else:
        # Add ok for found substances
        issues.append({
            "severity": "ok",
            "category": "reference_data",
            "message": f"Найдено {len(extracted['substances'])} веществ в тексте",
            "detail": ", ".join([s["formula"] for s in extracted["substances"][:5]]),
            "found": None,
            "expected": None
        })

    return issues


# ── observations checker ───────────────────────────────────────────────────────

# Text patterns that signal the student is describing stability / instability
_STABLE_AIR_PATTERN = re.compile(
    r'устойчив[а-я]*\s+(?:к\s+)?(?:на\s+)?воздух|'
    r'стабильн[а-я]*\s+(?:на\s+)?воздух|'
    r'не\s+реагирует\s+с\s+(?:кислородом|воздухом)|'
    r'не\s+окисляется',
    re.IGNORECASE,
)
_REACTIVE_AIR_PATTERN = re.compile(
    r'реагирует\s+с\s+(?:кислородом|воздухом)|'
    r'окисляется\s+на\s+воздух|'
    r'неустойчив[а-я]*\s+на\s+воздух|'
    r'разлагается\s+(?:на\s+)?воздух',
    re.IGNORECASE,
)
_HYGROSCOPIC_PATTERN = re.compile(
    r'гигроскопич[а-я]*|поглощает\s+влаг|притягивает\s+влаг',
    re.IGNORECASE,
)
_NOT_HYGROSCOPIC_PATTERN = re.compile(
    r'не\s+гигроскопич[а-я]*|не\s+поглощает\s+влаг',
    re.IGNORECASE,
)
_LIGHT_SENSITIVE_PATTERN = re.compile(
    r'разлагается\s+(?:на\s+)?свету|чувствителен\s+к\s+свету|'
    r'светочувствительн[а-я]*|хранить\s+в\s+тёмном',
    re.IGNORECASE,
)
_SOLUB_INSOLUBLE_PATTERN = re.compile(
    r'нерастворим[а-я]*|практически\s+нерастворим[а-я]*',
    re.IGNORECASE,
)
_SOLUB_SOLUBLE_PATTERN = re.compile(
    r'(?:хорошо|легко|очень)\s+растворим[а-я]*',
    re.IGNORECASE,
)

# Human-readable stability labels
_STABILITY_LABEL = {
    "stable":            "устойчив",
    "sensitive":         "чувствителен/умеренно нестабилен",
    "reactive":          "реагирует",
    "hygroscopic":       "гигроскопичен",
    "highly_hygroscopic": "сильно гигроскопичен",
    "unknown":           "неизвестна",
}

_SOLUB_LABEL = {
    "very_soluble":          "очень хорошо растворим",
    "soluble":               "хорошо растворим",
    "moderately_soluble":    "умеренно растворим",
    "slightly_soluble":      "малорастворим",
    "practically_insoluble": "практически нерастворим",
    "insoluble":             "нерастворим",
    "unknown":               "не определена",
}

# Which solubilityCodes are "insoluble" for purposes of conflict detection
_INSOLUBLE_CODES = {"insoluble", "practically_insoluble"}
# Which solubilityCodes are clearly "soluble"
_SOLUBLE_CODES   = {"very_soluble", "soluble"}


def _sentence_context(text: str, formula: str, n_after: int = 2) -> str:
    """
    Return only the sentences that contain *formula* plus up to *n_after*
    following sentences. Using sentence-level context prevents stability/
    solubility patterns for substance A from triggering checks for substance B
    that appears elsewhere in the text.
    """
    # Split on sentence-ending punctuation followed by whitespace or end
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    result: list[str] = []
    for i, sent in enumerate(sentences):
        if re.search(re.escape(formula), sent):
            end = min(len(sentences), i + n_after + 1)
            for s in sentences[i:end]:
                if s not in result:
                    result.append(s)
    return " ".join(result)


def check_observations(text, extracted):
    """
    Check observational descriptions in the text against the reference DB.

    Covers:
    1. Air-stability claims vs actual stability.air
    2. Hygroscopicity claims vs actual stability.moisture
    3. Light-sensitivity claims vs actual stability.light
    4. Solubility claims vs solubilityCode
    5. Form-dependent colour notes (CuSO4, CoCl2, etc.)
    """
    issues = []

    for substance in extracted["substances"]:
        formula = substance.get("formula", "")
        if not formula or formula not in SUBSTANCES_BY_FORMULA:
            continue
        ref = SUBSTANCES_BY_FORMULA[formula]
        st  = ref.get("stability", {})
        sol = ref.get("solubilityCode", "unknown")
        color_notes = ref.get("colorNotes", "")

        # Build a sentence-level window so A's claims don't bleed into B.
        # n_after=1 keeps the immediately-following sentence for context
        # while preventing distant substances from affecting each other.
        combined = _sentence_context(text, formula, n_after=1)

        # ── 1. Air-stability ────────────────────────────────────────────────────
        air_stability = st.get("air", "unknown")
        if air_stability in ("sensitive", "reactive"):
            if _STABLE_AIR_PATTERN.search(combined):
                issues.append({
                    "severity": "warning",
                    "category": "observations",
                    "message":  f"{formula}: ошибочное утверждение об устойчивости на воздухе",
                    "detail":   (f"В тексте указано, что {formula} устойчив на воздухе, "
                                 f"однако по справочным данным устойчивость вещества к воздуху: "
                                 f"«{_STABILITY_LABEL.get(air_stability, air_stability)}». "
                                 + (f"Примечание: {st['notes']}" if st.get('notes') else "")),
                    "found":    "устойчив на воздухе",
                    "expected": _STABILITY_LABEL.get(air_stability, air_stability),
                })
        elif air_stability == "stable":
            if _REACTIVE_AIR_PATTERN.search(combined):
                issues.append({
                    "severity": "warning",
                    "category": "observations",
                    "message":  f"{formula}: утверждение о реакции с воздухом не соответствует справочным данным",
                    "detail":   (f"Согласно базе данных, {formula} устойчив к кислороду воздуха "
                                 f"при обычных условиях."),
                    "found":    "реагирует с воздухом",
                    "expected": "устойчив на воздухе",
                })

        # ── 2. Hygroscopicity ──────────────────────────────────────────────────
        moisture = st.get("moisture", "unknown")
        if moisture in ("hygroscopic", "highly_hygroscopic"):
            if _NOT_HYGROSCOPIC_PATTERN.search(combined):
                issues.append({
                    "severity": "warning",
                    "category": "observations",
                    "message":  f"{formula}: ошибочное утверждение о негигроскопичности",
                    "detail":   (f"{formula} является "
                                 f"«{_STABILITY_LABEL.get(moisture, moisture)}» "
                                 f"по справочным данным."),
                    "found":    "не гигроскопичен",
                    "expected": _STABILITY_LABEL.get(moisture, moisture),
                })
            elif _HYGROSCOPIC_PATTERN.search(combined):
                issues.append({
                    "severity": "ok",
                    "category": "observations",
                    "message":  f"{formula}: гигроскопичность описана верно",
                    "detail":   (f"{formula} действительно "
                                 f"«{_STABILITY_LABEL.get(moisture, moisture)}»."),
                    "found":    "гигроскопичен",
                    "expected": _STABILITY_LABEL.get(moisture, moisture),
                })
        elif moisture == "stable":
            if _HYGROSCOPIC_PATTERN.search(combined):
                issues.append({
                    "severity": "warning",
                    "category": "observations",
                    "message":  f"{formula}: ошибочное утверждение о гигроскопичности",
                    "detail":   f"По справочным данным {formula} не является гигроскопичным.",
                    "found":    "гигроскопичен",
                    "expected": "не гигроскопичен",
                })

        # ── 3. Light sensitivity ───────────────────────────────────────────────
        light_stab = st.get("light", "unknown")
        if light_stab == "sensitive":
            if _LIGHT_SENSITIVE_PATTERN.search(combined):
                issues.append({
                    "severity": "ok",
                    "category": "observations",
                    "message":  f"{formula}: светочувствительность описана верно",
                    "detail":   f"{formula} действительно разлагается на свету.",
                    "found":    "чувствителен к свету",
                    "expected": "чувствителен к свету",
                })

        # ── 4. Solubility conflicts ────────────────────────────────────────────
        if sol != "unknown":
            if sol in _INSOLUBLE_CODES and _SOLUB_SOLUBLE_PATTERN.search(combined):
                issues.append({
                    "severity": "error",
                    "category": "observations",
                    "message":  f"{formula}: ошибка растворимости",
                    "detail":   (f"В тексте указано, что {formula} хорошо растворим, "
                                 f"однако по справочным данным он «{_SOLUB_LABEL.get(sol, sol)}»."),
                    "found":    "хорошо растворим",
                    "expected": _SOLUB_LABEL.get(sol, sol),
                })
            elif sol in _SOLUBLE_CODES and _SOLUB_INSOLUBLE_PATTERN.search(combined):
                issues.append({
                    "severity": "error",
                    "category": "observations",
                    "message":  f"{formula}: ошибка растворимости",
                    "detail":   (f"В тексте указано, что {formula} нерастворим, "
                                 f"однако по справочным данным он «{_SOLUB_LABEL.get(sol, sol)}»."),
                    "found":    "нерастворим",
                    "expected": _SOLUB_LABEL.get(sol, sol),
                })

        # ── 5. Colour-form contextual note ────────────────────────────────────
        # (colour-form notes are emitted by check_reference_data via colorNotes)
        pass

    return issues


# ── equation parsing & balancing ──────────────────────────────────────────────

# State-notation suffixes Tesseract / students write after formulas
_STATE_NOTATIONS = ['(s)', '(g)', '(l)', '(aq)', '(т)', '(г)', '(ж)', '(р)']


def normalize_equation_text(eq: str) -> str:
    """
    Normalise a raw equation string before any parsing.

    Operations (in order):
    1. Arrows  : ->, =>, —>, ⟶  →  →
    2. State notations: (s), (g), (l), (aq), (т), (г), (ж), (р)  removed
    3. Precipitate / gas markers: ↓ ↑  removed
    4. Complex bracket spacing: K3 [Fe(CN)6]  →  K3[Fe(CN)6]
    5. Hydrate spacing: CrCl3 6H2O  →  CrCl3·6H2O  (also handles CrCl3·6H2O already)
    6. Collapse multiple spaces
    """
    # 1. Arrow normalisation
    eq = re.sub(r'(?:=>|—>|⟶|->)', '→', eq)
    # 2. State notations
    for note in _STATE_NOTATIONS:
        eq = eq.replace(note, '')
    # 3. Precipitate / gas markers
    eq = re.sub(r'[↓↑]', '', eq)
    # 4. Space between formula-char and opening square bracket
    #    e.g. "K3 [Fe" → "K3[Fe",  "Fe(CN)6] + K3 [Fe" keeps working
    eq = re.sub(r'([A-Za-z0-9)\]])\s+\[', r'\1[', eq)
    # 5. Hydrate: "CrCl3 6H2O" → "CrCl3·6H2O"
    #    Matches: letter/digit/bracket, whitespace, optional digit(s), H2O
    eq = re.sub(r'([A-Za-z0-9)\]])\s+(\d*H2O\b)', r'\1·\2', eq)
    # Also accept already-correct "CrCl3·6H2O" — leave alone
    # 6. Collapse runs of spaces
    eq = re.sub(r'  +', ' ', eq).strip()
    return eq


def parse_term(term: str) -> dict:
    """
    Split a single term (possibly with leading coefficient) into
    {'coeff': int, 'formula': str}.

    Examples:
      '2FeCl3'        → coeff=2, formula='FeCl3'
      '2 FeCl3'       → coeff=2, formula='FeCl3'
      'K4[Fe(CN)6]'   → coeff=1, formula='K4[Fe(CN)6]'
      '3KSCN'         → coeff=3, formula='KSCN'
    """
    term = term.strip()
    m = re.match(r'^(\d+)\s*([A-Z\[].*)$', term)
    if m:
        return {'coeff': int(m.group(1)), 'formula': m.group(2).strip()}
    # No numeric prefix — coefficient is implicitly 1
    m = re.match(r'^([A-Z\[].*)$', term)
    if m:
        return {'coeff': 1, 'formula': m.group(1).strip()}
    return {'coeff': 1, 'formula': term}


def split_equation(eq: str):
    """
    Normalise *eq* and split it into left/right term lists.

    Returns a dict  {'left': [...], 'right': [...]}  where each element is the
    result of parse_term(), or None if the equation has no recognisable arrow.
    """
    eq = normalize_equation_text(eq)
    if '→' not in eq:
        return None
    left_str, right_str = eq.split('→', 1)
    left_terms  = [parse_term(t) for t in left_str.split('+')  if t.strip()]
    right_terms = [parse_term(t) for t in right_str.split('+') if t.strip()]
    return {'left': left_terms, 'right': right_terms, 'normalised': eq}


def count_atoms(formula: str) -> Counter:
    """
    Count atoms in a chemical formula.  Handles:
      - Parentheses with multiplier:   Pb(NO3)2
      - Square brackets with mult.:    K4[Fe(CN)6]
      - Hydrates via middle dot (·):   CrCl3·6H2O
      - Nested brackets:               Ca3(PO4)2, (NH4)2SO4

    Returns a Counter {element_symbol: total_count}.
    Uses a simple stack-based recursive descent; does NOT call eval().
    """

    def _parse(s: str, pos: int) -> tuple:
        """
        Parse from position *pos* until a closing bracket or end of string.
        Returns (Counter, new_pos).
        """
        counts: Counter = Counter()
        n = len(s)
        while pos < n:
            c = s[pos]

            # Opening bracket – recurse
            if c in '([':
                child, pos = _parse(s, pos + 1)
                # Read multiplier after the closing bracket
                j = pos
                while j < n and s[j].isdigit():
                    j += 1
                mult = int(s[pos:j]) if j > pos else 1
                pos = j
                for elem, cnt in child.items():
                    counts[elem] += cnt * mult

            # Closing bracket – return to parent
            elif c in ')]':
                return counts, pos + 1

            # Uppercase letter → start of element symbol
            elif c.isupper():
                j = pos + 1
                while j < n and s[j].islower():
                    j += 1
                elem = s[pos:j]
                pos = j
                # Subscript digits
                k = pos
                while k < n and s[k].isdigit():
                    k += 1
                subscript = int(s[pos:k]) if k > pos else 1
                pos = k
                counts[elem] += subscript

            else:
                pos += 1   # skip unexpected character

        return counts, pos

    # Handle hydrates: split on · and accumulate each fragment
    if '·' in formula:
        result: Counter = Counter()
        for fragment in formula.split('·'):
            fragment = fragment.strip()
            # fragment may be "6H2O" – the leading digit belongs to the whole fragment
            m = re.match(r'^(\d+)([A-Z].*)$', fragment)
            if m:
                mult = int(m.group(1))
                sub, _ = _parse(m.group(2), 0)
                for elem, cnt in sub.items():
                    result[elem] += cnt * mult
            else:
                sub, _ = _parse(fragment, 0)
                result.update(sub)
        return result

    counts, _ = _parse(formula, 0)
    return counts


def match_reaction_template(split_result: dict) -> dict | None:
    """
    Given the result of split_equation() (with 'left' and 'right' term lists),
    find the best-matching reaction template from REACTION_TEMPLATES.

    Matching rules:
      – reactants_required  ⊆ left_formulas   (all required reactants are present)
      – The function also returns whether the expected products match.

    Returns a dict:
      template          : the matched template dict
      reactants_match   : True (always True when returned)
      products_match    : True | False
      missing_products  : list of expected products absent from the right side
      extra_products    : list of right-side products not in products_expected
    Or None if no template's reactants are satisfied.
    """
    left_formulas  = {t['formula'] for t in split_result.get('left',  [])}
    right_formulas = {t['formula'] for t in split_result.get('right', [])}

    best = None
    best_score = -1  # number of matched required reactants

    for tmpl in REACTION_TEMPLATES:
        required = set(tmpl.get('reactants_required', []))
        if not required:
            continue
        if not required.issubset(left_formulas):
            continue   # not all required reactants present

        score = len(required)
        if score > best_score:
            best_score = score
            best = tmpl

    if best is None:
        return None

    expected_products = set(best.get('products_expected', []))
    missing = sorted(expected_products - right_formulas)
    extra   = sorted(right_formulas - expected_products -
                     set(best.get('allowed_products_optional', [])))

    return {
        'template': best,
        'reactants_match': True,
        'products_match': len(missing) == 0,
        'missing_products': missing,
        'extra_products': extra,
    }


def validate_equation(eq: str) -> dict:
    """
    Full pipeline: normalise → split → count atoms → template match.

    Returns a dict with field 'status':
      'unparsed'           – couldn't parse the equation
      'error_balancing'    – atoms don't balance
      'error_template'     – atoms balance, but products don't match known template
      'ok'                 – atoms balance AND template matches (or confirmed correct)
      'ok_unknown_template'– atoms balance, no matching template found

    Additional fields always present:
      balanced    : True | False | None
      detail      : human-readable Russian explanation
      normalised  : normalised equation string

    Present when status != 'unparsed':
      left_atoms, right_atoms : dicts

    Present when status == 'error_balancing':
      unbalanced_elements : list[str]

    Present when a template was matched:
      template_id, template_name_ru, reaction_type,
      observation_hints, products_match,
      missing_products, extra_products
    """
    def _unparsed(reason: str, norm: str) -> dict:
        return {
            'status': 'unparsed',
            'message': 'Не удалось разобрать уравнение',
            'details': {'reason': reason},
            'normalised': norm,
        }

    split = split_equation(eq)
    if split is None:
        return _unparsed('Стрелка реакции не найдена (используйте → или ->)', eq)

    left_terms  = split['left']
    right_terms = split['right']
    norm        = split['normalised']

    if not left_terms or not right_terms:
        return _unparsed('Не удалось разобрать вещества в уравнении', norm)

    # Accumulate atom counts for each side
    try:
        left_atoms: Counter = Counter()
        for term in left_terms:
            atoms = count_atoms(term['formula'])
            if not atoms:
                raise ValueError(f"Пустой счёт атомов для '{term['formula']}'")
            for elem, cnt in atoms.items():
                left_atoms[elem] += term['coeff'] * cnt

        right_atoms: Counter = Counter()
        for term in right_terms:
            atoms = count_atoms(term['formula'])
            if not atoms:
                raise ValueError(f"Пустой счёт атомов для '{term['formula']}'")
            for elem, cnt in atoms.items():
                right_atoms[elem] += term['coeff'] * cnt
    except Exception as exc:
        return _unparsed(f'Ошибка разбора формулы: {exc}', norm)

    # Build diff dict for every mismatched element
    all_elements = sorted(set(left_atoms) | set(right_atoms))
    diff = {}
    for elem in all_elements:
        l = left_atoms.get(elem, 0)
        r = right_atoms.get(elem, 0)
        if l != r:
            diff[elem] = {'left': l, 'right': r}

    if diff:
        # Compact human-readable summary: "I: 2←→0, S: 0←→1"
        diff_str = ', '.join(f"{e}: {v['left']}←→{v['right']}" for e, v in diff.items())
        return {
            'status': 'error_balancing',
            'message': 'Уравнение не сбалансировано',
            'details': {
                'diff': diff,
                'diff_summary': diff_str,
                'left_atoms':  dict(left_atoms),
                'right_atoms': dict(right_atoms),
            },
            'normalised': norm,
        }

    # ── atoms balanced → template matching ───────────────────────────────────
    tmatch = match_reaction_template(split)

    if tmatch is None:
        return {
            'status': 'ok_unknown_template',
            'message': 'Уравнение сбалансировано, но шаблон реакции не найден в базе',
            'details': {
                'left_atoms':  dict(left_atoms),
                'right_atoms': dict(right_atoms),
            },
            'normalised': norm,
        }

    tmpl = tmatch['template']
    common_tmpl = {
        'template_id':       tmpl.get('id'),
        'template_name_ru':  tmpl.get('name_ru', ''),
        'reaction_type':     tmpl.get('reaction_type', ''),
        'observation_hints': tmpl.get('observation_hints', []),
        'balanced_example':  tmpl.get('balanced_example', ''),
    }

    if tmatch['products_match']:
        return {
            'status': 'ok',
            'message': f"Уравнение сбалансировано и соответствует шаблону «{tmpl.get('name_ru', tmpl['id'])}»",
            'details': {
                **common_tmpl,
                'left_atoms':  dict(left_atoms),
                'right_atoms': dict(right_atoms),
            },
            'normalised': norm,
        }
    else:
        return {
            'status': 'error_template',
            'message': 'Реакция уравнена, но не соответствует ожидаемому шаблону',
            'details': {
                **common_tmpl,
                'missing_products':    tmatch['missing_products'],
                'unexpected_products': tmatch['extra_products'],
                'left_atoms':          dict(left_atoms),
                'right_atoms':         dict(right_atoms),
            },
            'normalised': norm,
        }


def _equation_issue(result: dict) -> dict:
    """
    Convert a validate_equation() result into a check-issue dict
    with rich human-readable text for the front-end.

    Returned dict always contains:
      severity   : 'ok' | 'warning' | 'error'
      category   : 'equation'
      message    : short heading (Russian)
      detail     : multi-sentence explanation (Russian)
      found      : normalised equation string (truncated)
      expected   : corrective hint or None
      eq_status  : the raw validate_equation status string
      eq_details : the raw details dict from validate_equation
    """
    status   = result['status']
    norm     = result.get('normalised', '')
    details  = result.get('details', {})
    short_eq = norm if len(norm) <= 80 else norm[:77] + '...'

    # ── unparsed ──────────────────────────────────────────────────────────────
    if status == 'unparsed':
        reason = details.get('reason', '')
        return {
            'severity': 'warning',
            'category': 'equation',
            'message':  'Не удалось проверить уравнение',
            'detail':   (f'Уравнение «{short_eq}» не удалось разобрать. '
                         f'Причина: {reason}. '
                         f'Убедитесь, что стрелка записана как → или ->, '
                         f'а формулы содержат только латинские буквы.'),
            'found':      short_eq,
            'expected':   None,
            'eq_status':  status,
            'eq_details': details,
        }

    # ── error_balancing ───────────────────────────────────────────────────────
    if status == 'error_balancing':
        diff     = details.get('diff', {})
        diff_str = details.get('diff_summary', '')
        # Build a verbose per-element explanation
        lines = []
        for elem, counts in diff.items():
            l, r = counts['left'], counts['right']
            if l > r:
                lines.append(f'{elem}: слева {l}, справа {r} (лишний элемент слева)')
            else:
                lines.append(f'{elem}: слева {l}, справа {r} (не хватает слева)')
        verbose = '; '.join(lines) if lines else diff_str
        return {
            'severity': 'error',
            'category': 'equation',
            'message':  'Уравнение не сбалансировано',
            'detail':   (f'В уравнении «{short_eq}» количество атомов '
                         f'слева и справа не совпадает. {verbose}. '
                         f'Расставьте коэффициенты так, чтобы число атомов '
                         f'каждого элемента совпадало на обеих сторонах.'),
            'found':      short_eq,
            'expected':   'Сбалансированное уравнение (равное число атомов с обеих сторон)',
            'eq_status':  status,
            'eq_details': details,
        }

    # ── error_template ────────────────────────────────────────────────────────
    if status == 'error_template':
        tmpl_name  = details.get('template_name_ru', details.get('template_id', ''))
        missing    = details.get('missing_products', [])
        unexpected = details.get('unexpected_products', [])
        example    = details.get('balanced_example', '')
        hints      = details.get('observation_hints', [])

        parts = []
        if missing:
            parts.append(f'отсутствуют ожидаемые продукты: {", ".join(missing)}')
        if unexpected:
            parts.append(f'присутствуют неожиданные вещества: {", ".join(unexpected)}')
        exp_text = example if example else (
            'Продукты должны быть: ' + ', '.join(missing) if missing else '')

        hint_str = f' Наблюдаемые признаки правильной реакции: {", ".join(hints)}.' if hints else ''

        return {
            'severity':  'error',
            'category':  'equation',
            'message':   f'Неверные продукты реакции — {tmpl_name}',
            'detail':    (f'Уравнение «{short_eq}» атомарно сбалансировано, '
                          f'но продукты не соответствуют шаблону «{tmpl_name}»: '
                          f'{"; ".join(parts)}.{hint_str}'),
            'found':      short_eq,
            'expected':   exp_text,
            'eq_status':  status,
            'eq_details': details,
        }

    # ── ok ────────────────────────────────────────────────────────────────────
    if status == 'ok':
        tmpl_name = details.get('template_name_ru', '')
        rtype     = details.get('reaction_type', '')
        hints     = details.get('observation_hints', [])
        hint_str  = f' Визуальный признак: {", ".join(hints)}.' if hints else ''
        rtype_ru  = {'precipitation': 'осаждение', 'qualitative': 'качественная реакция',
                     'neutralization': 'нейтрализация'}.get(rtype, rtype)
        type_str  = f' Тип реакции: {rtype_ru}.' if rtype_ru else ''
        return {
            'severity':  'ok',
            'category':  'equation',
            'message':   f'Уравнение верно — {tmpl_name}',
            'detail':    (f'Уравнение «{short_eq}» сбалансировано '
                          f'и соответствует шаблону «{tmpl_name}».{type_str}{hint_str}'),
            'found':      short_eq,
            'expected':   None,
            'eq_status':  status,
            'eq_details': details,
        }

    # ── ok_unknown_template ───────────────────────────────────────────────────
    return {
        'severity':  'ok',
        'category':  'equation',
        'message':   'Уравнение сбалансировано',
        'detail':    (f'Уравнение «{short_eq}» сбалансировано, '
                      f'но шаблон реакции для данного набора реагентов '
                      f'не найден в базе. Предметная проверка продуктов не выполнена.'),
        'found':      short_eq,
        'expected':   None,
        'eq_status':  status,
        'eq_details': details,
    }


def check_equations(extracted):
    """Check all found equations using validate_equation()."""
    issues = []
    equations = extracted.get("equations", [])

    if not equations:
        issues.append({
            "severity": "warning",
            "category": "equation",
            "message":  "Химические уравнения в тексте не найдены",
            "detail":   ("В тексте отчёта не обнаружено ни одного химического уравнения. "
                         "Убедитесь, что уравнения реакций записаны в формате "
                         "«левая часть → правая часть» (стрелка → или ->)."),
            "found":    None,
            "expected": None,
        })
        return issues

    for eq in equations:
        issues.append(_equation_issue(validate_equation(eq)))

    return issues


# ── calculation checker ───────────────────────────────────────────────────────

def check_calculations(text, extracted):
    """Check calculations for arithmetic correctness."""
    issues = []
    calculations = extracted.get("calculations", [])

    # Look for explicit calculations like "C = 0.5 * 2 = 1.0" patterns
    calc_full_pattern = re.compile(
        r'([A-Za-zА-Яа-я]+)\s*=\s*([\d.,]+)\s*[*/×÷]\s*([\d.,]+)\s*=\s*([\d.,]+)',
        re.IGNORECASE
    )

    for match in calc_full_pattern.finditer(text):
        var = match.group(1)
        op1 = float(match.group(2).replace(",", "."))
        op2 = float(match.group(3).replace(",", "."))
        result_stated = float(match.group(4).replace(",", "."))

        # Determine operation (assume multiplication from context, check division too)
        expected_mult = op1 * op2
        expected_div = op1 / op2 if op2 != 0 else None

        tol = max(0.01, abs(result_stated) * 0.01)
        if abs(result_stated - expected_mult) <= tol:
            issues.append({
                "severity": "ok",
                "category": "calculation",
                "message": f"Расчёт {var} = {op1} × {op2} = {result_stated} верен",
                "detail": None,
                "found": str(result_stated),
                "expected": str(round(expected_mult, 4))
            })
        elif expected_div is not None and abs(result_stated - expected_div) <= tol:
            issues.append({
                "severity": "ok",
                "category": "calculation",
                "message": f"Расчёт {var} = {op1} / {op2} = {result_stated} верен",
                "detail": None,
                "found": str(result_stated),
                "expected": str(round(expected_div, 4))
            })
        else:
            issues.append({
                "severity": "error",
                "category": "calculation",
                "message": f"Возможная ошибка в расчёте {var}",
                "detail": f"Найдено: {result_stated}, возможное значение (умножение): {round(expected_mult, 4)}",
                "found": str(result_stated),
                "expected": str(round(expected_mult, 4))
            })

    # Also use sympy for simpler expressions
    try:
        from sympy import sympify, N
        simple_calc = re.compile(r'=\s*([\d.,]+(?:\s*[+\-*/]\s*[\d.,]+)+)\s*=\s*([\d.,]+)')
        for match in simple_calc.finditer(text):
            expr_str = match.group(1).replace(",", ".").replace("×", "*").replace("÷", "/")
            result_stated = float(match.group(2).replace(",", "."))
            try:
                expected = float(N(sympify(expr_str)))
                tol = max(0.01, abs(result_stated) * 0.02)
                if abs(result_stated - expected) > tol:
                    issues.append({
                        "severity": "error",
                        "category": "calculation",
                        "message": f"Арифметическая ошибка: {expr_str} ≠ {result_stated}",
                        "detail": f"Правильный результат: {round(expected, 4)}",
                        "found": str(result_stated),
                        "expected": str(round(expected, 4))
                    })
            except:
                pass
    except ImportError:
        pass

    if not issues:
        # Check for simple C=n/V pattern verification
        cnv_pattern = re.compile(
            r'[Cc]\s*=\s*n\s*/\s*V\s*=\s*([\d.,]+)\s*/\s*([\d.,]+)\s*=\s*([\d.,]+)',
            re.IGNORECASE
        )
        for match in cnv_pattern.finditer(text):
            n = float(match.group(1).replace(",", "."))
            v = float(match.group(2).replace(",", "."))
            c_stated = float(match.group(3).replace(",", "."))
            if v != 0:
                c_expected = n / v
                tol = max(0.001, abs(c_stated) * 0.02)
                if abs(c_stated - c_expected) > tol:
                    issues.append({
                        "severity": "error",
                        "category": "calculation",
                        "message": "Ошибка в расчёте концентрации C = n/V",
                        "detail": f"n={n}, V={v}, найдено C={c_stated}, ожидается C={round(c_expected, 4)}",
                        "found": str(c_stated),
                        "expected": str(round(c_expected, 4))
                    })
                else:
                    issues.append({
                        "severity": "ok",
                        "category": "calculation",
                        "message": f"Расчёт концентрации C = {n}/{v} = {c_stated} верен",
                        "detail": None,
                        "found": str(c_stated),
                        "expected": str(round(c_expected, 4))
                    })

    if not issues:
        issues.append({
            "severity": "warning",
            "category": "calculation",
            "message": "Расчёты не найдены или не удалось их проверить",
            "detail": "Используйте формат: 'C = n/V = 0.5/1.0 = 0.5' для автоматической проверки",
            "found": None,
            "expected": None
        })

    return issues

# ── originality checker ───────────────────────────────────────────────────────

def get_word_frequencies(text):
    """Get word frequency vector from text."""
    words = re.findall(r'\b[а-яёa-z]+\b', text.lower())
    return Counter(words)

def cosine_similarity(vec1, vec2):
    """Compute cosine similarity between two frequency dicts."""
    all_words = set(vec1.keys()) | set(vec2.keys())
    dot = sum(vec1.get(w, 0) * vec2.get(w, 0) for w in all_words)
    mag1 = math.sqrt(sum(v**2 for v in vec1.values()))
    mag2 = math.sqrt(sum(v**2 for v in vec2.values()))
    if mag1 == 0 or mag2 == 0:
        return 0
    return dot / (mag1 * mag2)

def check_originality(text):
    """Check text originality against template reports."""
    if len(text.strip()) < 100:
        return {
            "score": 1.0,
            "isOriginal": True,
            "suspiciousFragments": []
        }

    text_freq = get_word_frequencies(text)
    suspicious_fragments = []
    max_similarity = 0.0

    for template in TEMPLATE_REPORTS:
        template_freq = get_word_frequencies(template)
        sim = cosine_similarity(text_freq, template_freq)
        if sim > 0.4:
            suspicious_fragments.append(template[:100] + "..." if len(template) > 100 else template)
        max_similarity = max(max_similarity, sim)

    # Also check sentence-level similarity
    sentences = re.split(r'[.!?]\s+', text)
    for sentence in sentences:
        if len(sentence.split()) < 5:
            continue
        sent_freq = get_word_frequencies(sentence)
        for template in TEMPLATE_REPORTS:
            template_freq = get_word_frequencies(template)
            sim = cosine_similarity(sent_freq, template_freq)
            if sim > 0.7:
                frag = sentence.strip()[:80]
                if frag not in suspicious_fragments:
                    suspicious_fragments.append(frag)

    originality_score = max(0.0, 1.0 - max_similarity)
    is_original = originality_score > 0.5

    return {
        "score": round(originality_score, 3),
        "isOriginal": is_original,
        "suspiciousFragments": suspicious_fragments[:5]
    }

# ── HTML report generator ─────────────────────────────────────────────────────

def generate_html_report(filename, extracted, issues, originality, summary):
    """Generate an HTML report of the check results."""
    severity_color = {"error": "#dc2626", "warning": "#d97706", "ok": "#16a34a"}
    severity_label = {"error": "Ошибка", "warning": "Предупреждение", "ok": "OK"}
    category_label = {
        "reference_data": "Справочные данные",
        "equation": "Уравнения",
        "calculation": "Расчёты",
        "originality": "Оригинальность",
        "parsing": "Парсинг"
    }

    issues_html = ""
    for issue in issues:
        color = severity_color.get(issue["severity"], "#6b7280")
        sev = severity_label.get(issue["severity"], issue["severity"])
        cat = category_label.get(issue["category"], issue["category"])
        detail_html = f"<p style='color:#6b7280;margin:4px 0 0 0'>{issue.get('detail','')}</p>" if issue.get("detail") else ""
        found_exp = ""
        if issue.get("found") or issue.get("expected"):
            found_exp = f"<p style='font-size:12px;color:#6b7280;margin:4px 0 0 0'>Найдено: {issue.get('found','—')} | Ожидалось: {issue.get('expected','—')}</p>"

        issues_html += f"""
        <div style='border-left:4px solid {color};padding:8px 12px;margin:8px 0;background:#f9fafb;border-radius:4px'>
          <span style='background:{color};color:white;padding:2px 6px;border-radius:3px;font-size:12px;font-weight:bold'>{sev}</span>
          <span style='background:#e5e7eb;color:#374151;padding:2px 6px;border-radius:3px;font-size:12px;margin-left:6px'>{cat}</span>
          <p style='margin:6px 0 0 0;font-weight:500'>{issue['message']}</p>
          {detail_html}
          {found_exp}
        </div>"""

    orig_pct = round(originality["score"] * 100)
    orig_color = "#16a34a" if originality["isOriginal"] else "#dc2626"
    suspicious_html = ""
    if originality["suspiciousFragments"]:
        frags = "".join(f"<li>{f}</li>" for f in originality["suspiciousFragments"])
        suspicious_html = f"<ul style='color:#6b7280;font-size:13px'>{frags}</ul>"

    substances_html = ""
    for s in extracted.get("substances", []):
        props = "; ".join(f"{k}: {v}" for k, v in s.get("properties", {}).items())
        substances_html += f"<tr><td>{s.get('name','')}</td><td>{s.get('formula','')}</td><td>{props}</td></tr>"

    equations_html = "".join(f"<li style='font-family:monospace'>{eq}</li>" for eq in extracted.get("equations", []))

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<title>Отчёт о проверке: {filename}</title>
<style>
  body{{font-family:Arial,sans-serif;max-width:900px;margin:40px auto;padding:0 20px;color:#111827}}
  h1{{color:#1e3a8a;border-bottom:2px solid #3b82f6;padding-bottom:8px}}
  h2{{color:#1d4ed8;margin-top:30px}}
  .stat{{display:inline-block;padding:16px 24px;border-radius:8px;text-align:center;margin:8px;min-width:100px}}
  table{{width:100%;border-collapse:collapse;margin:12px 0}}
  th{{background:#eff6ff;text-align:left;padding:8px;border:1px solid #dbeafe}}
  td{{padding:8px;border:1px solid #e5e7eb;vertical-align:top}}
</style>
</head>
<body>
<h1>Проверка лабораторного отчёта</h1>
<p><strong>Файл:</strong> {filename}</p>
<h2>Итоги проверки</h2>
<div>
  <div class="stat" style="background:#f0fdf4;border:1px solid #bbf7d0">
    <div style="font-size:28px;font-weight:bold;color:#16a34a">{summary['passed']}</div>
    <div style="color:#6b7280;font-size:13px">Пройдено</div>
  </div>
  <div class="stat" style="background:#fef2f2;border:1px solid #fecaca">
    <div style="font-size:28px;font-weight:bold;color:#dc2626">{summary['errors']}</div>
    <div style="color:#6b7280;font-size:13px">Ошибок</div>
  </div>
  <div class="stat" style="background:#fffbeb;border:1px solid #fde68a">
    <div style="font-size:28px;font-weight:bold;color:#d97706">{summary['warnings']}</div>
    <div style="color:#6b7280;font-size:13px">Предупреждений</div>
  </div>
  <div class="stat" style="background:#eff6ff;border:1px solid #bfdbfe">
    <div style="font-size:28px;font-weight:bold;color:#1d4ed8">{summary['total']}</div>
    <div style="color:#6b7280;font-size:13px">Всего проверок</div>
  </div>
</div>
<h2>Оригинальность текста</h2>
<p>Оценка: <strong style="color:{orig_color}">{orig_pct}%</strong> — {'Оригинальный текст' if originality['isOriginal'] else 'Обнаружены совпадения с шаблонами'}</p>
{suspicious_html}
<h2>Извлечённые данные</h2>
<h3>Вещества</h3>
<table><thead><tr><th>Название</th><th>Формула</th><th>Свойства</th></tr></thead>
<tbody>{substances_html if substances_html else '<tr><td colspan=3>Вещества не найдены</td></tr>'}</tbody></table>
<h3>Уравнения реакций</h3>
{"<ul>" + equations_html + "</ul>" if equations_html else "<p>Уравнения не найдены</p>"}
<h2>Результаты проверки</h2>
{issues_html}
<p style="color:#9ca3af;font-size:12px;margin-top:40px">Сгенерировано: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
</body></html>"""

# ── main orchestrator ─────────────────────────────────────────────────────────

def check_report(text, filename="report.txt"):
    """Main entry point to check a report."""
    extracted = extract_data(text)
    issues = []

    issues.extend(check_reference_data(text, extracted))
    issues.extend(check_observations(text, extracted))
    issues.extend(check_equations(extracted))
    issues.extend(check_calculations(text, extracted))

    originality = check_originality(text)
    if not originality["isOriginal"]:
        issues.append({
            "severity": "warning",
            "category": "originality",
            "message": f"Оригинальность текста низкая ({round(originality['score']*100)}%)",
            "detail": "Найдены фрагменты, похожие на типовые шаблоны отчётов",
            "found": str(round(originality["score"], 2)),
            "expected": "> 0.5"
        })
    else:
        issues.append({
            "severity": "ok",
            "category": "originality",
            "message": f"Текст выглядит оригинальным ({round(originality['score']*100)}%)",
            "detail": None,
            "found": str(round(originality["score"], 2)),
            "expected": None
        })

    errors = sum(1 for i in issues if i["severity"] == "error")
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    passed = sum(1 for i in issues if i["severity"] == "ok")

    summary = {
        "total": len(issues),
        "errors": errors,
        "warnings": warnings,
        "passed": passed
    }

    html_report = generate_html_report(filename, extracted, issues, originality, summary)

    return {
        "filename": filename,
        "extractedData": extracted,
        "issues": issues,
        "originality": originality,
        "summary": summary,
        "htmlReport": html_report
    }


if __name__ == "__main__":
    # Read input from stdin: JSON with keys "text", "filename", OR "file_bytes_b64", "filename"
    import base64
    input_data = json.loads(sys.stdin.read())

    if "file_bytes_b64" in input_data:
        file_bytes = base64.b64decode(input_data["file_bytes_b64"])
        filename = input_data.get("filename", "report.txt")
        text = parse_document(file_bytes, filename)
    else:
        text = input_data.get("text", "")
        filename = input_data.get("filename", "report.txt")

    if text.startswith("[") and ("parse error" in text or "OCR error" in text):
        result = {
            "filename": filename,
            "extractedData": {"substances": [], "equations": [], "calculations": [], "text": ""},
            "issues": [{"severity": "error", "category": "parsing", "message": text, "detail": None, "found": None, "expected": None}],
            "originality": {"score": 1.0, "isOriginal": True, "suspiciousFragments": []},
            "summary": {"total": 1, "errors": 1, "warnings": 0, "passed": 0},
            "htmlReport": f"<html><body><h1>Ошибка парсинга: {text}</h1></body></html>"
        }
    else:
        result = check_report(text, filename)

    print(json.dumps(result, ensure_ascii=False))
