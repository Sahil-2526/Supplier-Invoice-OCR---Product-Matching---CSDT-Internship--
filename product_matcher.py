import csv
import json
import os
import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple


UNIT_ALIASES = {
    "l": "L",
    "ltr": "L",
    "litre": "L",
    "litres": "L",
    "liter": "L",
    "liters": "L",
    "ml": "ml",
    "kg": "kg",
    "kgs": "kg",
    "kilo": "kg",
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "mm": "mm",
    "cm": "cm",
    "m": "m",
    "mtr": "m",
    "meter": "m",
    "meters": "m",
    "inch": "inch",
    "pcs": "pcs",
    "pc": "pcs",
    "nos": "pcs",
    "no": "pcs",
    "box": "box",
    "bag": "bag",
    "roll": "roll",
    "set": "set",
}

KNOWN_BRANDS = (
    "ultratech",
    "acc",
    "ambuja",
    "shree",
    "berger",
    "asian paints",
    "nerolac",
    "dulux",
    "tata",
    "jsw",
    "sail",
    "finolex",
    "astral",
    "supreme",
    "pidilite",
    "fevicol",
    "havells",
    "polycab",
)

STOP_TOKENS = {
    "the",
    "and",
    "for",
    "with",
    "of",
    "grade",
    "emulsion",
    "paint",
    "cement",
    "pack",
    "size",
}

HARD_BLOCK_PENALTIES = {
    "brand_mismatch",
    "pack_size_mismatch",
    "pack_unit_mismatch",
}


def normalize_unit(unit: Optional[str]) -> Optional[str]:
    if not unit:
        return None
    cleaned = re.sub(r"[^a-zA-Z]", "", str(unit)).lower().strip()
    return UNIT_ALIASES.get(cleaned, cleaned or None)


def normalize_text(text: str) -> str:
    text = str(text or "").lower()
    text = re.sub(r"(\d+(?:\.\d+)?)\s*([a-zA-Z]+)", r"\1 \2", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def tokenize_text(text: str) -> List[str]:
    return [t for t in normalize_text(text).split() if t not in STOP_TOKENS]


def extract_brand(text: str, known_brands: Tuple[str, ...] = KNOWN_BRANDS) -> Optional[str]:
    lower = normalize_text(text)
    for brand in sorted(known_brands, key=len, reverse=True):
        if re.search(rf"\b{re.escape(brand)}\b", lower):
            return brand
    return None


def extract_pack_size(text: str) -> Optional[Tuple[float, str]]:
    """
    Extracts normalized `(value, unit)` for pack/dimension specs like `1L`, `10 Ltr`,
    `50kg`, `12mm`, `16mm`, `1 inch`.
    """
    norm = normalize_text(text)
    match = re.search(
        r"\b(\d+(?:\.\d+)?)\s*(l|ltr|litre|litres|liter|liters|ml|kg|kgs|g|gm|gms|mm|cm|m|mtr|inch)\b",
        norm,
    )
    if not match:
        return None

    val = float(match.group(1))
    unit = normalize_unit(match.group(2))
    if unit is None:
        return None

    if unit == "ml":
        return (round(val / 1000.0, 6), "L")
    if unit == "g":
        return (round(val / 1000.0, 6), "kg")
    return (val, unit)


def load_product_master(csv_path: str) -> List[Dict[str, Any]]:
    products: List[Dict[str, Any]] = []
    if not csv_path or not os.path.exists(csv_path):
        return products

    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("name") or "").strip()
            if not name:
                continue

            rate_raw = row.get("master_rate")
            master_rate = None
            if rate_raw not in (None, ""):
                try:
                    master_rate = float(str(rate_raw).replace(",", "").strip())
                except ValueError:
                    master_rate = None

            brand = (row.get("brand") or "").strip().lower() or extract_brand(name)
            unit = normalize_unit(row.get("unit"))
            pack_size = extract_pack_size(f"{name} {row.get('pack_size') or ''} {unit or ''}")
            if unit is None and pack_size is not None:
                unit = pack_size[1]

            products.append({
                "sku": (row.get("sku") or "").strip() or None,
                "name": name,
                "brand": brand,
                "unit": unit,
                "pack_size": pack_size,
                "master_rate": master_rate,
                "_norm_name": normalize_text(name),
                "_tokens": set(tokenize_text(name)),
            })

    return products


def _text_similarity(a: str, b: str, tokens_a: set, tokens_b: set) -> float:
    seq_ratio = SequenceMatcher(None, a, b).ratio()
    if not tokens_a or not tokens_b:
        return seq_ratio
    jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
    return 0.65 * seq_ratio + 0.35 * jaccard


def match_text_similarity_baseline(
    description: str,
    catalog: List[Dict[str, Any]],
    top_k: int = 3,
) -> Dict[str, Any]:
    """Method 1: Pure text-similarity baseline (ignores brand/pack_size conflicts)."""
    norm_desc = normalize_text(description)
    desc_tokens = set(tokenize_text(description))

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for prod in catalog:
        score = _text_similarity(norm_desc, prod["_norm_name"], desc_tokens, prod["_tokens"])
        scored.append((score, prod))

    scored.sort(key=lambda x: x[0], reverse=True)
    best_score, best_prod = scored[0] if scored else (0.0, {})

    candidates = [
        {
            "sku": p.get("sku"),
            "name": p.get("name"),
            "master_rate": p.get("master_rate"),
            "score": round(s, 4),
        }
        for s, p in scored[:top_k]
    ]

    return {
        "method": "text_similarity",
        "sku": best_prod.get("sku"),
        "name": best_prod.get("name"),
        "master_rate": best_prod.get("master_rate"),
        "unit": best_prod.get("unit"),
        "score": round(best_score, 4),
        "candidates": candidates,
    }


def match_attribute_aware(
    description: str,
    catalog: List[Dict[str, Any]],
    item_unit: Optional[str] = None,
    auto_accept_threshold: float = 0.72,
    ambiguity_margin: float = 0.05,
    top_k: int = 3,
) -> Dict[str, Any]:
    """
    Method 2: Attribute-aware matcher using text similarity + brand + pack_size + unit.
    Hard-blocks auto-assignment on brand or pack-size conflicts and flags ambiguous
    or low-confidence matches for human review.
    """
    if not catalog:
        return {
            "method": "attribute_aware",
            "sku": None,
            "name": None,
            "master_rate": None,
            "unit": normalize_unit(item_unit),
            "score": 0.0,
            "status": "unmatched",
            "review_reason": "empty_catalog",
            "candidates": [],
        }

    dynamic_brands = tuple(
        {p["brand"] for p in catalog if p.get("brand")} | set(KNOWN_BRANDS)
    )
    norm_desc = normalize_text(description)
    desc_tokens = set(tokenize_text(description))
    desc_brand = extract_brand(description, known_brands=dynamic_brands)
    desc_pack = extract_pack_size(description)
    norm_item_unit = normalize_unit(item_unit)

    scored: List[Tuple[float, Dict[str, Any], Dict[str, Any]]] = []
    for prod in catalog:
        base_score = _text_similarity(norm_desc, prod["_norm_name"], desc_tokens, prod["_tokens"])
        score = base_score
        penalties: List[str] = []
        bonuses: List[str] = []

        # Brand check
        prod_brand = prod.get("brand")
        if desc_brand and prod_brand:
            if desc_brand == prod_brand:
                score += 0.12
                bonuses.append("brand_match")
            else:
                score -= 0.25
                penalties.append("brand_mismatch")

        # Pack size check (prevents 1L vs 10L or 12mm vs 16mm collisions)
        prod_pack = prod.get("pack_size")
        if desc_pack and prod_pack:
            if desc_pack[1] == prod_pack[1]:
                if abs(desc_pack[0] - prod_pack[0]) < 1e-6:
                    score += 0.18
                    bonuses.append("pack_size_match")
                else:
                    score -= 0.35
                    penalties.append("pack_size_mismatch")
            else:
                score -= 0.20
                penalties.append("pack_unit_mismatch")

        # Unit check
        prod_unit = prod.get("unit")
        effective_unit = norm_item_unit or (desc_pack[1] if desc_pack else None)
        if effective_unit and prod_unit:
            if effective_unit == prod_unit:
                score += 0.05
                bonuses.append("unit_match")
            else:
                score -= 0.15
                penalties.append("unit_mismatch")

        clamped = max(0.0, min(1.0, score))
        meta = {
            "base_score": round(base_score, 4),
            "bonuses": bonuses,
            "penalties": penalties,
        }
        scored.append((clamped, prod, meta))

    scored.sort(key=lambda x: x[0], reverse=True)
    best_score, best_prod, best_meta = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0

    candidates = [
        {
            "sku": p.get("sku"),
            "name": p.get("name"),
            "master_rate": p.get("master_rate"),
            "unit": p.get("unit"),
            "score": round(s, 4),
            "bonuses": m["bonuses"],
            "penalties": m["penalties"],
        }
        for s, p, m in scored[:top_k]
    ]

    has_hard_block = any(p in HARD_BLOCK_PENALTIES for p in best_meta["penalties"])
    is_ambiguous = (
        len(scored) > 1
        and (best_score - second_score) < ambiguity_margin
        and best_score >= 0.45
    )

    if has_hard_block:
        status = "attribute_mismatch"
        review_reason = "attribute_mismatch"
        assigned_sku = None
        assigned_master_rate = None
    elif best_score < auto_accept_threshold:
        status = "low_confidence"
        review_reason = "low_confidence_match"
        assigned_sku = None
        assigned_master_rate = None
    elif is_ambiguous:
        status = "ambiguous"
        review_reason = "ambiguous_candidates"
        assigned_sku = None
        assigned_master_rate = None
    else:
        status = "matched"
        review_reason = None
        assigned_sku = best_prod.get("sku")
        assigned_master_rate = best_prod.get("master_rate")

    return {
        "method": "attribute_aware",
        "sku": assigned_sku,
        "name": best_prod.get("name"),
        "master_rate": assigned_master_rate,
        "unit": best_prod.get("unit") or norm_item_unit,
        "score": round(best_score, 4),
        "status": status,
        "review_reason": review_reason,
        "extracted_brand": desc_brand,
        "extracted_pack_size": desc_pack,
        "candidates": candidates,
    }


def match_invoice_items(
    invoice_data: Dict[str, Any],
    catalog: List[Dict[str, Any]],
    mode: str = "attribute_aware",
    auto_accept_threshold: float = 0.72,
    ambiguity_margin: float = 0.05,
) -> Dict[str, Any]:
    """
    Matches all `items` in an invoice JSON dict without overwriting `invoice_rate`.
    Clears stale parser review flags when a match succeeds and rates align, and
    flags ambiguous, low-confidence, or attribute-mismatched items for review.
    """
    items = invoice_data.get("items", [])
    review_reasons = list(invoice_data.get("review_reason", []))
    existing_map: Dict[int, List[str]] = {
        entry[0]: list(entry[1])
        for entry in review_reasons
        if isinstance(entry, (list, tuple)) and len(entry) >= 2
    }

    for idx, item in enumerate(items):
        desc = str(item.get("product_description") or "")
        item_unit = item.get("unit")

        if mode == "baseline":
            res = match_text_similarity_baseline(desc, catalog)
            item["sku"] = res["sku"]
            item["master_rate"] = res["master_rate"]
            item["match_meta"] = res
            continue

        res = match_attribute_aware(
            description=desc,
            catalog=catalog,
            item_unit=item_unit,
            auto_accept_threshold=auto_accept_threshold,
            ambiguity_margin=ambiguity_margin,
        )
        item["match_meta"] = res
        fields = existing_map.setdefault(idx, [])

        if res["status"] == "matched":
            item["sku"] = res["sku"]
            item["master_rate"] = res["master_rate"]
            if not item.get("unit") and res.get("unit"):
                item["unit"] = res["unit"]
            if "product_description" in fields:
                fields.remove("product_description")
        else:
            item["sku"] = None
            item["master_rate"] = None
            if "product_description" not in fields:
                fields.append("product_description")

        # Re-evaluate rate mismatch without overwriting invoice_rate
        inv_rate = item.get("invoice_rate")
        master_rate = item.get("master_rate")
        rate_mismatch = (
            master_rate is None
            or inv_rate is None
            or abs(float(master_rate) - float(inv_rate)) > 1e-6
        )
        if rate_mismatch:
            if "invoice_rate" not in fields:
                fields.append("invoice_rate")
        else:
            if "invoice_rate" in fields:
                fields.remove("invoice_rate")

        if not fields:
            existing_map.pop(idx, None)

    rebuilt_reasons = [[k, v] for k, v in sorted(existing_map.items(), key=lambda x: x[0])]
    invoice_data["review_reason"] = rebuilt_reasons
    invoice_data["review_required"] = len(rebuilt_reasons) > 0
    return invoice_data


if __name__ == "__main__":
    catalog = load_product_master("data/product_master.csv")
    sample_desc = "Apex Ultima Ext Emulsion 1 Ltr"
    print("Baseline:", json.dumps(match_text_similarity_baseline(sample_desc, catalog), indent=2))
    print("Attribute-aware:", json.dumps(match_attribute_aware(sample_desc, catalog), indent=2))