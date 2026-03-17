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

COLOR_PATTERN = re.compile(
    r'(?:цвет|color|colour|окраска|окрашен)[^\w]*([а-яёА-ЯЁa-zA-Z\-]+(?:\s+[а-яёА-ЯЁa-zA-Z\-]+)?)',
    re.IGNORECASE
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

        for pos in substance_positions:
            nearby_text = text[max(0, pos-50):pos+300]
            mp_in_nearby = MELTING_POINT_PATTERN.findall(nearby_text)
            for mp_str in mp_in_nearby:
                try:
                    mp_val = float(mp_str.replace(",", "."))
                    ref_mp = ref.get("meltingPoint")
                    if ref_mp is not None:
                        diff = abs(mp_val - ref_mp)
                        tolerance = max(5, abs(ref_mp) * 0.05)
                        if diff > tolerance:
                            issues.append({
                                "severity": "error",
                                "category": "reference_data",
                                "message": f"Неверная температура плавления для {formula}",
                                "detail": f"Найдено: {mp_val}°C, ожидается: {ref_mp}°C",
                                "found": f"{mp_val}°C",
                                "expected": f"{ref_mp}°C"
                            })
                        else:
                            issues.append({
                                "severity": "ok",
                                "category": "reference_data",
                                "message": f"Температура плавления {formula} указана верно ({mp_val}°C)",
                                "detail": None,
                                "found": f"{mp_val}°C",
                                "expected": f"{ref_mp}°C"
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
            ref_color = ref.get("color", "").lower()
            for color in color_in_nearby_matches:
                color_lower = color.strip().lower()
                if ref_color and ref_color not in color_lower and color_lower not in ref_color:
                    issues.append({
                        "severity": "warning",
                        "category": "reference_data",
                        "message": f"Возможно неверный цвет для {formula}",
                        "detail": f"Найдено: '{color.strip()}', ожидается: '{ref_color}'",
                        "found": color.strip(),
                        "expected": ref_color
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

# ── equation balancer ─────────────────────────────────────────────────────────

def parse_formula(formula_str):
    """Parse a chemical formula into element counts."""
    element_pattern = re.compile(r'([A-Z][a-z]?)(\d*)')
    counts = Counter()
    for elem, num in element_pattern.findall(formula_str):
        counts[elem] += int(num) if num else 1
    return counts

def parse_equation_side(side_str):
    """Parse one side of a chemical equation into list of (coefficient, formula) tuples."""
    side_str = side_str.strip()
    term_pattern = re.compile(r'(\d*)\s*([A-Z][A-Za-z0-9()·]+)')
    terms = []
    for coeff_str, formula in term_pattern.findall(side_str):
        coeff = int(coeff_str) if coeff_str else 1
        terms.append((coeff, formula))
    return terms

def count_atoms(side_terms):
    """Count total atoms on one side of an equation."""
    total = Counter()
    for coeff, formula in side_terms:
        parsed = parse_formula(formula)
        for elem, count in parsed.items():
            total[elem] += coeff * count
    return total

def check_equation_balance(equation_str):
    """Check if a chemical equation is balanced. Returns (is_balanced, detail)."""
    # Normalize arrow
    for arrow in ['→', '->', '⟶', '=']:
        if arrow in equation_str:
            parts = equation_str.split(arrow, 1)
            break
    else:
        return None, "Стрелка реакции не найдена"

    if len(parts) != 2:
        return None, "Невалидное уравнение"

    left_str, right_str = parts
    # Remove state notations (s), (g), (l), (aq), ↓, ↑
    for notation in ['(s)', '(g)', '(l)', '(aq)', '↓', '↑', '(т)', '(г)', '(ж)', '(р)']:
        left_str = left_str.replace(notation, '')
        right_str = right_str.replace(notation, '')

    # Split by +
    left_terms_strs = [t.strip() for t in left_str.split('+') if t.strip()]
    right_terms_strs = [t.strip() for t in right_str.split('+') if t.strip()]

    left_terms = []
    for t in left_terms_strs:
        parsed = parse_equation_side(t)
        left_terms.extend(parsed)

    right_terms = []
    for t in right_terms_strs:
        parsed = parse_equation_side(t)
        right_terms.extend(parsed)

    if not left_terms or not right_terms:
        return None, "Не удалось распознать формулы в уравнении"

    left_atoms = count_atoms(left_terms)
    right_atoms = count_atoms(right_terms)

    # Compare
    all_elements = set(left_atoms.keys()) | set(right_atoms.keys())
    unbalanced = []
    for elem in sorted(all_elements):
        l = left_atoms.get(elem, 0)
        r = right_atoms.get(elem, 0)
        if l != r:
            unbalanced.append(f"{elem}: {l} (лев.) ≠ {r} (прав.)")

    if unbalanced:
        return False, "Дисбаланс атомов: " + "; ".join(unbalanced)
    else:
        return True, "Уравнение сбалансировано"

def check_equations(extracted):
    """Check all found equations."""
    issues = []
    equations = extracted.get("equations", [])

    if not equations:
        issues.append({
            "severity": "warning",
            "category": "equation",
            "message": "Химические уравнения в тексте не найдены",
            "detail": "Проверьте формат уравнений: используйте '→' или '->' для стрелки",
            "found": None,
            "expected": None
        })
        return issues

    for eq in equations:
        is_balanced, detail = check_equation_balance(eq)
        short_eq = eq[:80] + "..." if len(eq) > 80 else eq
        if is_balanced is None:
            issues.append({
                "severity": "warning",
                "category": "equation",
                "message": f"Не удалось проверить уравнение",
                "detail": f"{detail}: {short_eq}",
                "found": short_eq,
                "expected": None
            })
        elif is_balanced:
            issues.append({
                "severity": "ok",
                "category": "equation",
                "message": f"Уравнение сбалансировано",
                "detail": short_eq,
                "found": short_eq,
                "expected": None
            })
        else:
            issues.append({
                "severity": "error",
                "category": "equation",
                "message": f"Уравнение не сбалансировано",
                "detail": detail,
                "found": short_eq,
                "expected": "Сбалансированное уравнение"
            })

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
