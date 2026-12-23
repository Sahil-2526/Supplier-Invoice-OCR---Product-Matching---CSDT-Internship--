import csv
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

import easyocr
from easy_ocr import extract_lines_from_file


DATE_FORMATS = [
    "%d %b %Y",
    "%d %B %Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d.%m.%Y",
]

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
    "vat",
    "v.a.t",
    "service charge",
    "grand total",
    "total amount",
    "net total",
    "net to pay",
    "total payable",
    "total",
)

HEADER_SKIP_PREFIXES = (
    "invoice",
    "inv ",
    "bill no",
    "bill to",
    "from:",
    "no:",
    "date",
    "dated",
    "gstin",
    "tin ",
    "phone",
    "tel",
    "mob",
    "address",
    "table",
    "cashier",
    "item",
    "dish",
    "sl.",
    "s.no",
    "description",
    "qty",
    "quantity",
    "rate",
    "price",
    "amount",
    "amnt",
    "subtotal",
    "sub total",
    "discount",
    "gst",
    "grand total",
    "total",
)

UNIT_MAP = {
    "l": "L",
    "ltr": "L",
    "ml": "ml",
    "kg": "kg",
    "g": "g",
    "gm": "g",
    "pcs": "pcs",
    "pc": "pcs",
    "nos": "pcs",
    "no": "pcs",
    "box": "box",
    "bag": "bag",
    "roll": "roll",
    "set": "set",
    "mtr": "mtr",
    "m": "m",
}

NON_REVIEW_REASON_FIELDS = {"sku", "unit", "master_rate"}

NUMERIC_FIELDS = {"subtotal", "discount", "gst", "grand_total", "quantity", "invoice_rate"}


class OCRLine:
    def __init__(self, text: str, confidence: float = 1.0):
        self.text = text
        self.confidence = confidence


def normalize_ocr_lines(
    raw_lines: Iterable[Any],
    default_confidence: float = 0.9,
) -> List[OCRLine]:
    normalized: List[OCRLine] = []

    for line in raw_lines:
        if isinstance(line, OCRLine):
            txt = re.sub(r"\s+", " ", line.text).strip()
            if txt:
                normalized.append(OCRLine(txt, float(line.confidence)))
        elif isinstance(line, str):
            txt = re.sub(r"\s+", " ", line).strip()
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
                if txt:
                    normalized.append(OCRLine(txt, conf))
            elif len(line) >= 3 and isinstance(line[1], str):
                txt = re.sub(r"\s+", " ", line[1]).strip()
                conf = float(line[2]) if line[2] is not None else default_confidence
                if txt:
                    normalized.append(OCRLine(txt, conf))
    return normalized


def parse_number(text: str) -> Optional[float]:
    cleaned_txt = re.sub(r"(?:inr|rs\.?|₹|\$|,)", "", text, flags=re.IGNORECASE).strip()
    nums = re.findall(r"-?\d+(?:\.\d+)?", cleaned_txt)
    return float(nums[-1]) if nums else None


def extract_supplier_name(lines: List[OCRLine]) -> Tuple[Optional[str], Optional[float]]:
    for line in lines[:6]:
        cleaned = re.sub(r"\b(?:tax\s+)?invoice\b.*$", "", line.text, flags=re.IGNORECASE).strip(" -|:")
        lower = cleaned.lower()
        if not lower or any(lower.startswith(p) for p in HEADER_SKIP_PREFIXES):
            continue
        if re.fullmatch(r"[\d\s./:-]+", lower):
            continue
        if re.search(r"[A-Za-z]{3,}", cleaned):
            return cleaned, line.confidence
    return None, None


def extract_invoice_number(lines: List[OCRLine]) -> Tuple[Optional[str], Optional[float]]:
    pattern = re.compile(
        r"\b(?:invoice\s*(?:no|num|number|#)|inv\s*(?:no|#)|bill\s*no|ref\s*no|no)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/-]{2,})",
        re.IGNORECASE,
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
        if not has_date_label and not re.search(r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}", m.group(1)):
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
        if "gstin" in low:
            continue

        val = parse_number(line.text)
        if val is None:
            continue

        if "subtotal" in low or "sub total" in low or "sub-total" in low:
            results["subtotal"] = (val, line.confidence)
        elif "discount" in low or re.search(r"\bdisc\b", low):
            results["discount"] = (abs(val), line.confidence)
        elif re.search(r"\b(?:gst|cgst|sgst|igst)\b", low):
            prev_val, prev_conf = results["gst"]
            if prev_val is not None and ("cgst" in low or "sgst" in low):
                min_conf = min(prev_conf or 1.0, line.confidence)
                results["gst"] = (round(prev_val + val, 2), min_conf)
            else:
                results["gst"] = (val, line.confidence)
        elif "grand total" in low or "total payable" in low or "net total" in low or "net to pay" in low:
            results["grand_total"] = (val, line.confidence)
        elif re.search(r"\btotal\b", low) and "subtotal" not in low:
            if results["grand_total"][0] is None:
                results["grand_total"] = (val, line.confidence)

    return results


def is_summary_or_header_line(text: str) -> bool:
    low = text.lower().strip()
    if any(kw in low for kw in TOTAL_KEYWORDS):
        return True
    if any(low.startswith(p) for p in HEADER_SKIP_PREFIXES):
        return True
    return False


def parse_item_line(line: OCRLine, line_no: int) -> Optional[Dict[str, Any]]:
    if is_summary_or_header_line(line.text):
        return None

    cleaned = re.sub(r"(?:inr|rs\.?|₹|\$)", " ", line.text, flags=re.IGNORECASE)
    cleaned = re.sub(r"[*#|]", " ", cleaned)
    tokens = cleaned.split()
    if len(tokens) < 3:
        return None

    nums: List[float] = []
    unit: Optional[str] = None
    idx = len(tokens) - 1

    # Step 1: Collect up to 3 trailing numeric columns (qty, rate, amount)
    while idx >= 0 and len(nums) < 3:
        tok = tokens[idx].replace(",", "")
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            nums.insert(0, float(tok))
            idx -= 1
        elif tok.lower() in UNIT_MAP and unit is None and len(nums) == 0:
            unit = UNIT_MAP[tok.lower()]
            idx -= 1
        else:
            break

    # Step 2: Handle `<qty> <unit> <rate> <amount>` (e.g. "Cement 2 bag 400 800")
    # without stripping pack sizes like "Apex Ultima 10 Ltr 2 500"
    if (
        len(nums) == 2
        and unit is None
        and idx >= 1
        and tokens[idx].lower() in UNIT_MAP
        and re.fullmatch(r"\d+(?:\.\d+)?", tokens[idx - 1].replace(",", ""))
    ):
        cand_qty = float(tokens[idx - 1].replace(",", ""))
        cand_rate, cand_amt = nums[0], nums[1]
        if abs(cand_qty * cand_rate - cand_amt) <= max(1.0, 0.02 * abs(cand_amt)):
            unit = UNIT_MAP[tokens[idx].lower()]
            nums.insert(0, cand_qty)
            idx -= 2

    if len(nums) < 2:
        return None

    desc_tokens = tokens[: idx + 1]
    desc = " ".join(desc_tokens).strip(" .-")
    desc = re.sub(r"^\d+[\).\s-]+", "", desc).strip()
    if len(desc) < 2 or not re.search(r"[A-Za-z]{2,}", desc):
        return None

    if len(nums) >= 3:
        qty, rate = nums[-3], nums[-2]
    else:
        qty, rate = nums[-2], nums[-1]

    return {
        "line_no": line_no,
        "product_description": desc,
        "quantity": qty,
        "unit": unit,
        "invoice_rate": rate,
        "sku": None,
        "master_rate": None,
        "_confidences": {
            "product_description": line.confidence,
            "quantity": line.confidence,
            "unit": line.confidence if unit is not None else 1.0,
            "invoice_rate": line.confidence,
        },
    }


def load_master_lookup(csv_path: str) -> Dict[str, Dict[str, Any]]:
    lookup: Dict[str, Dict[str, Any]] = {}
    if not csv_path or not os.path.exists(csv_path):
        return lookup
    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("name") or "").strip().lower()
            if not name:
                continue
            rate_raw = row.get("master_rate")
            raw_unit = (row.get("unit") or "").strip()
            lookup[name] = {
                "sku": (row.get("sku") or "").strip() or None,
                "master_rate": float(rate_raw) if rate_raw not in (None, "") else None,
                "unit": UNIT_MAP.get(raw_unit.lower(), raw_unit) if raw_unit else None,
            }
    return lookup


def parse_ocr_to_json(
    file_name: str,
    raw_lines: Iterable[Any],
    master_lookup: Optional[Dict[str, Dict[str, Any]]] = None,
    confidence_threshold: float = 0.8,
) -> Dict[str, Any]:
    lines = normalize_ocr_lines(raw_lines)
    master_lookup = {k.strip().lower(): v for k, v in (master_lookup or {}).items()}

    supplier_name, supplier_conf = extract_supplier_name(lines)
    invoice_number, inv_num_conf = extract_invoice_number(lines)
    invoice_date, inv_date_conf = extract_invoice_date(lines)
    totals = extract_totals(lines)

    header_fields = {
        "supplier_name": (supplier_name, supplier_conf),
        "invoice_number": (invoice_number, inv_num_conf),
        "invoice_date": (invoice_date, inv_date_conf),
        "subtotal": totals["subtotal"],
        "discount": totals["discount"],
        "gst": totals["gst"],
        "grand_total": totals["grand_total"],
    }

    review_reason: List[List[Any]] = []
    bad_header: List[str] = []
    for field, (val, conf) in header_fields.items():
        if val is None or conf is None or conf < confidence_threshold:
            if field not in NON_REVIEW_REASON_FIELDS:
                bad_header.append(field)
    if bad_header:
        review_reason.append([-1, bad_header])

    parsed_items: List[Dict[str, Any]] = []
    for line in lines:
        item = parse_item_line(line, line_no=len(parsed_items) + 1)
        if item is None:
            continue

        matched = master_lookup.get(item["product_description"].strip().lower(), {})
        sku = matched.get("sku")
        master_rate = matched.get("master_rate")
        item["sku"] = sku
        item["master_rate"] = master_rate
        if item["unit"] is None and matched.get("unit") is not None:
            item["unit"] = matched["unit"]

        confs = item.pop("_confidences")
        bad_item_fields: List[str] = []

        for f_name in ("product_description", "quantity", "unit", "invoice_rate"):
            f_conf = confs.get(f_name)
            if item.get(f_name) is None or f_conf is None or f_conf < confidence_threshold:
                if f_name not in NON_REVIEW_REASON_FIELDS and f_name not in bad_item_fields:
                    bad_item_fields.append(f_name)

        if item.get("unit") is None or sku is None or master_rate is None:
            if "product_description" not in bad_item_fields:
                bad_item_fields.append("product_description")

        inv_rate = item["invoice_rate"]
        rate_mismatch = (
            master_rate is None
            or inv_rate is None
            or abs(float(master_rate) - float(inv_rate)) > 1e-6
        )
        if rate_mismatch and "invoice_rate" not in bad_item_fields:
            bad_item_fields.append("invoice_rate")

        bad_item_fields = [f for f in bad_item_fields if f not in NON_REVIEW_REASON_FIELDS]
        if bad_item_fields:
            review_reason.append([len(parsed_items), bad_item_fields])

        parsed_items.append(item)

    return {
        "file_name": file_name,
        "supplier_name": supplier_name,
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "subtotal": totals["subtotal"][0],
        "discount": totals["discount"][0],
        "gst": totals["gst"][0],
        "grand_total": totals["grand_total"][0],
        "review_required": len(review_reason) > 0,
        "review_reason": review_reason,
        "items": parsed_items,
    }


def extract_invoice_json(
    file_path: str,
    reader: Optional[easyocr.Reader] = None,
    master_csv_path: str = "data/product_master.csv",
    confidence_threshold: float = 0.8,
) -> Dict[str, Any]:
    row_lines = extract_lines_from_file(file_path, reader=reader)
    master_lookup = load_master_lookup(master_csv_path)

    return parse_ocr_to_json(
        file_name=os.path.basename(file_path),
        raw_lines=row_lines,
        master_lookup=master_lookup,
        confidence_threshold=confidence_threshold,
    )


def _cast_input(field: str, raw_val: str, current_val: Any) -> Any:
    raw_val = raw_val.strip()
    if raw_val == "":
        return current_val
    if field in NUMERIC_FIELDS:
        cleaned = (
            raw_val.replace(",", "")
            .replace("₹", "")
            .replace("Rs.", "")
            .replace("INR", "")
            .strip()
        )
        try:
            return float(cleaned)
        except ValueError:
            return current_val
    return raw_val


def _sync_item_from_master(
    item: Dict[str, Any],
    master_lookup: Dict[str, Dict[str, Any]],
) -> None:
    desc = str(item.get("product_description") or "").strip().lower()
    if not desc:
        return

    matched = master_lookup.get(desc)
    if not matched:
        return

    if matched.get("sku") is not None:
        item["sku"] = matched["sku"]
    if matched.get("master_rate") is not None:
        item["master_rate"] = matched["master_rate"]
    if matched.get("unit") is not None:
        item["unit"] = matched["unit"]


def _recheck_header_fields(
    invoice_data: Dict[str, Any],
    fields: List[str],
) -> List[str]:
    remaining: List[str] = []
    for field in fields:
        val = invoice_data.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            remaining.append(field)
    return remaining


def _recheck_item_fields(
    item: Dict[str, Any],
    fields: List[str],
) -> List[str]:
    remaining: List[str] = []
    desc = item.get("product_description")
    qty = item.get("quantity")
    inv_rate = item.get("invoice_rate")
    master_rate = item.get("master_rate")
    sku = item.get("sku")
    unit = item.get("unit")

    for field in fields:
        if field in NON_REVIEW_REASON_FIELDS:
            continue
        if field == "product_description":
            desc_missing = desc is None or (isinstance(desc, str) and not desc.strip())
            master_missing = unit is None or sku is None or master_rate is None
            if desc_missing or master_missing:
                remaining.append("product_description")
        elif field == "quantity":
            if qty is None:
                remaining.append("quantity")
        elif field == "invoice_rate":
            rate_mismatch = (
                master_rate is None
                or inv_rate is None
                or abs(float(master_rate) - float(inv_rate)) > 1e-6
            )
            if inv_rate is None or rate_mismatch:
                remaining.append("invoice_rate")
        else:
            val = item.get(field)
            if val is None or (isinstance(val, str) and not val.strip()):
                remaining.append(field)

    return remaining


def prompt_for_reviews(
    invoice_data: Dict[str, Any],
    master_lookup: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    master_lookup = {k.strip().lower(): v for k, v in (master_lookup or {}).items()}
    reasons = invoice_data.get("review_reason", [])
    items = invoice_data.get("items", [])
    updated_reasons: List[List[Any]] = []

    for entry in reasons:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        idx, fields = entry[0], list(entry[1])

        if idx == -1:
            print("\n--- Header / Totals Needs Review ---")
            for field in fields:
                current = invoice_data.get(field)
                ans = input(f"Enter {field} [current: {current!r}] (press Enter to keep): ")
                invoice_data[field] = _cast_input(field, ans, current)

            still_bad = _recheck_header_fields(invoice_data, fields)
            if still_bad:
                updated_reasons.append([-1, still_bad])

        elif isinstance(idx, int) and 0 <= idx < len(items):
            item = items[idx]
            print(f"\n--- Item #{idx + 1} (line_no={item.get('line_no')}) Needs Review ---")
            desc_changed = False

            for field in fields:
                if field in NON_REVIEW_REASON_FIELDS:
                    continue
                current = item.get(field)
                ans = input(f"Enter {field} [current: {current!r}] (press Enter to keep): ")
                updated = _cast_input(field, ans, current)
                item[field] = updated

                if field == "product_description" and updated != current:
                    desc_changed = True

            _sync_item_from_master(item, master_lookup)

            if item.get("unit") is None and (desc_changed or "unit" in item):
                unit_ans = input(
                    f"Enter unit for {item.get('product_description')!r} [current: None] (press Enter to skip): "
                ).strip()
                if unit_ans:
                    item["unit"] = UNIT_MAP.get(unit_ans.lower(), unit_ans)

            print(
                f"Updated -> desc={item.get('product_description')!r}, "
                f"unit={item.get('unit')!r}, sku={item.get('sku')!r}, "
                f"master_rate={item.get('master_rate')!r}"
            )

            still_bad_item = _recheck_item_fields(item, fields)
            if still_bad_item:
                updated_reasons.append([idx, still_bad_item])

    invoice_data["review_reason"] = updated_reasons
    invoice_data["review_required"] = len(updated_reasons) > 0
    return invoice_data


def save_result_json(
    result_json: Dict[str, Any],
    output_dir: str = "outputs",
    file_name: Optional[str] = None,
) -> str:
    target_dir = (output_dir or "").strip() or "."
    os.makedirs(target_dir, exist_ok=True)

    base_name = file_name or result_json.get("file_name") or "invoice_result.json"
    stem, ext = os.path.splitext(base_name)
    out_name = f"{stem}.json" if ext.lower() != ".json" else base_name
    out_path = os.path.join(target_dir, out_name)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result_json, f, indent=2, ensure_ascii=False, default=str)

    return out_path


if __name__ == "__main__":
    invoice_path = "data/invoices/dev/invoice_2.pdf"
    master_csv_path = "data/product_master.csv"

    result_json = extract_invoice_json(invoice_path, master_csv_path=master_csv_path)

    if result_json["review_required"]:
        master_lookup = load_master_lookup(master_csv_path)
        result_json = prompt_for_reviews(result_json, master_lookup=master_lookup)

    saved_path = save_result_json(result_json, output_dir="outputs", file_name="invoice.json")
    print(f"Saved JSON to: {saved_path}")
    print("\n--- Final JSON ---")
    print(json.dumps(result_json, indent=2))