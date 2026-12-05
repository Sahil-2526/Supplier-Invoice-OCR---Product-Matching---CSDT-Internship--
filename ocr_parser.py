import re
from typing import Iterable, Any, List, Optional, Tuple, Dict
from datetime import datetime

# Date and time layout
DATE_FORMATS = [
    "%d %b %Y",     
    "%d %B %Y",     
    "%d-%m-%Y",     
    "%d/%m/%Y",     
    "%Y-%m-%d",     
    "%d.%m.%Y",     
]

# Layout for total amount
TOTAL_KEYWORDS = (
    "subtotal",
    "sub total",
    "sub-total",
    "discount",
    "disc",
    "gst",
    "cgst",
    "sgst",
    "igst",
    "grand total",
    "total amount",
    "net total",
    "total payable",
    "total",
)

# Layout for skipping metadata
HEADER_SKIP_PREFIXES = (
    "invoice",
    "inv ",
    "bill no",
    "date",
    "dated",
    "gstin",
    "phone",
    "mob",
    "address",
    "item",
    "sl.",
    "s.no",
    "description",
    "qty",
    "quantity",
    "rate",
    "amount",
    "subtotal",
    "sub total",
    "discount",
    "gst",
    "grand total",
    "total",
)

# One OCR Line and its confidence 
class OCRLine:
    def __init__(self, text, confidence = 1.0):
        self.text = text
        self.confidence = confidence

# Accepted lines for normalization
'''
List of :
1. Strings
2. Tuples, List : (text, confidence) or (location, text, confidence)
3. Dictionary {"text" : ..., "confidence" : ...}
'''
def normalize_ocr_lines(raw_lines : Iterable[Any], default_confidence : float = 0.9) -> List[OCRLine]:
    normalized: List[OCRLine] = []

    for line in raw_lines:
        if isinstance(line, OCRLine):
            txt = re.sub(r"\s+", " ", line.text).strip()
            if txt:
                normalized.append(OCRLine(txt, float(line.confidence)))
        elif isinstance(line, str):
            txt = re.sub(r"\s+", " ", line.text).strip()
            if txt:
                normalized.append(OCRLine(txt, default_confidence))
        elif isinstance(line, dict):
            txt = re.sub(r"\s+", " ", str(line.get("text", ""))).strip()
            conf = float(line.get("confidence", default_confidence))
            if txt:
                normalized.append(OCRLine(txt, conf))
        elif isinstance(line, (tuple, list)):
            if len(line) == 2 and isinstance(line[0], str):
                txt = re.sub(r"\s+", " ", line[0]).strip()
                conf = float(line[1]) if line[1] is not None else default_confidence
                if txt :
                    normalized.append(OCRLine(txt, conf))
            elif len(line) == 3 and isinstance(line[1], str):
                txt = re.sub(r"\s+", " ", line[1]).strip()
                conf = float(line[2]) if line[2] is not None else default_confidence
                if txt:
                    normalized.append(OCRLine(txt, conf))
    return normalized

def parse_number(text: str) -> Optional[float]:
    cleaned_txt = re.sub(r"(?:inr|rs\.?|₹|,)", "", text, re.IGNORECASE).strip()
    num = re.search(r"-?\d+(?:\.\d+)?", cleaned_txt)
    return float(num.group(0)) if num else None

def extract_supplier_name(lines: List[OCRLine]) -> Tuple[Optional[str], Optional[float]]:
    for line in lines:
        lower = line.text.lower().strip()
        if not lower or any(lower.startswith(p) for p in HEADER_SKIP_PREFIXES):
            continue 
        if re.fullmatch(r"[\d\s./:-]+", lower):
            continue
        if re.search(r"[A-Za-z]{3,}", line.text):
            return line.text.strip(), line.confidence
    return None, None

def extract_invoice_number(lines : List[OCRLine]) -> Tuple[Optional[str], Optional[float]]:
    pattern = re.compile(
        r"\b(?:invoice\s*(?:no|num|number|#)|inv\s*(?:no|#)|bill\s*no|ref\s*no)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/-]{2,})",
        re.IGNORECASE
    )
    for line in lines:
        inv = pattern.search(line.text)
        if inv:
            return inv.group(1).strip(), line.confidence
    return None, None

def extract_invoice_date(lines: List[OCRLine]) -> Tuple[Optional[str], Optional[float]]:
    date_pattern = re.compile(
        r"\b(?:invoice\s*date|purchase\s*date|bill\s*date|date|dated)?\s*[:#-]?\s*"
        r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{4}-\d{2}-\d{2})",
        re.IGNORECASE,
    )
    for line in lines:
        has_date_label = bool(re.search(r"\b(?:date|dated)\b", line.text, re.IGNORECASE))
        m = date_pattern.search(line.text)
        if not m:
            continue
        if not has_date_label and not re.search(
            r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{4}-\d{2}-\d{2})"
            , m.group(1)):
            continue
        raw_dt = re.sub(r"\s+", " ", m.group(1).strip())
        for fmt in DATE_FORMATS:
            try:
                parsed = datetime.strptime(raw_dt, fmt).strftime("%Y-%m-%d")
                return parsed, line.confidence
            except ValueError:
                continue
        return raw_dt, line.confidence
    return None, None

def extract_totals(lines: List[OCRLine]) -> Dict[str, Tuple[Optional[float], Optional[float]]]:
    results: Dict[str, Tuple[Optional[float], Optional[float]]] = {
        "subtotal": (None, None),
        "discount": (0.0, 1.0),
        "gst": (None, None),
        "grand_total": (None, None),
    }

    for line in lines:
        low = line.text.lower().strip()
        val = parse_number(line.text)
        if val is None:
            continue

        if "subtotal" in low or "sub total" in low or "sub-total" in low:
            results["subtotal"] = (val, line.confidence)
        elif "discount" in low or re.search(r"\bdisc\b", low):
            results["discount"] = (abs(val), line.confidence)
        elif "gst" in low or "cgst" in low or "sgst" in low or "igst" in low:
            # gst or cgst+sgst
            prev_val, prev_conf = results["gst"]
            if prev_val is not None and ("cgst" in low or "sgst" in low):
                min_conf = min(prev_conf or 1.0, line.confidence)
                results["gst"] = (round(prev_val + val, 2), min_conf)
            else:
                results["gst"] = (val, line.confidence)
        elif "grand total" in low or "total payable" in low or "net total" in low:
            results["grand_total"] = (val, line.confidence)
        elif re.search(r"\btotal\b", low):
            if results["grand_total"][0] is None:
                results["grand_total"] = (val, line.confidence)

    return results

def is_summary_or_header_line(text: str) -> bool:
    low = text.lower().strip()
    if any(kw in low for kw in TOTAL_KEYWORDS):
        return True
    if any(low.startswith(p) for p in ("invoice", "inv ", "bill no", "date", "dated", "gstin", "s.no", "sl.", "description")):
        return True
    return False