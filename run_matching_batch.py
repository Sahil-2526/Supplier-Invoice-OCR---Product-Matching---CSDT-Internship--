import copy
import glob
import json
import os
from typing import Any, Dict, List

from product_matcher import (
    load_product_master,
    match_invoice_items,
)


def _snapshot_items(invoice_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "line_no": item.get("line_no"),
            "product_description": item.get("product_description"),
            "invoice_rate": item.get("invoice_rate"),
            "unit": item.get("unit"),
            "sku": item.get("sku"),
            "master_rate": item.get("master_rate"),
        }
        for item in invoice_data.get("items", [])
    ]


def run_batch_checks(
    outputs_dir: str = "outputs",
    master_csv_path: str = "data/product_master.csv",
) -> None:
    catalog = load_product_master(master_csv_path)
    json_files = sorted(glob.glob(os.path.join(outputs_dir, "*.json")))

    if not json_files:
        print(f"No JSON files found in {outputs_dir!r}.")
        return

    print(f"Loaded {len(catalog)} master products from {master_csv_path}")
    print(f"Checking {len(json_files)} JSON file(s) in {outputs_dir!r}...\n")

    for path in json_files:
        with open(path, "r", encoding="utf-8") as f:
            original = json.load(f)

        # Skip summary/report files if any exist in outputs/
        if "items" not in original or not isinstance(original["items"], list):
            continue

        before_items = _snapshot_items(original)
        before_reasons = copy.deepcopy(original.get("review_reason", []))
        before_required = bool(original.get("review_required", False))

        # 1a. Baseline run (non-destructive copy)
        baseline_doc = copy.deepcopy(original)
        baseline_doc = match_invoice_items(baseline_doc, catalog, mode="baseline")

        # 1b. Attribute-aware run (non-destructive copy)
        attr_doc = copy.deepcopy(original)
        attr_doc = match_invoice_items(attr_doc, catalog, mode="attribute_aware")

        print(f"=== {os.path.basename(path)} (items={len(before_items)}) ===")
        print(
            f"  review_required: before={before_required} -> after={attr_doc.get('review_required')} | "
            f"reasons before={before_reasons} -> after={attr_doc.get('review_reason')}"
        )

        for idx, item in enumerate(attr_doc.get("items", [])):
            before = before_items[idx]
            base_item = baseline_doc["items"][idx]
            meta = item.get("match_meta", {})

            inv_rate_before = before.get("invoice_rate")
            inv_rate_after = item.get("invoice_rate")
            rate_preserved = inv_rate_before == inv_rate_after

            status = meta.get("status")
            reason = meta.get("review_reason")
            candidates = meta.get("candidates", [])
            top_candidate = candidates[0] if candidates else {}

            # Spot-check warnings
            flags: List[str] = []
            if not rate_preserved:
                flags.append(f"RATE_MUTATED({inv_rate_before}->{inv_rate_after})")
            if status == "attribute_mismatch":
                flags.append("BLOCKED_ATTR_MISMATCH")
            elif status == "ambiguous":
                flags.append("BLOCKED_AMBIGUOUS")
            elif status == "low_confidence":
                flags.append("LOW_CONFIDENCE")

            before_had_flag = any(
                isinstance(r, (list, tuple)) and len(r) >= 2 and r[0] == idx and r[1]
                for r in before_reasons
            )
            after_entry = next(
                (r for r in attr_doc.get("review_reason", []) if isinstance(r, (list, tuple)) and r[0] == idx),
                None,
            )
            if before_had_flag and after_entry is None:
                flags.append("STALE_FLAG_CLEARED")

            joined_flags = ", ".join(flags)
            flag_str = f" [{joined_flags}]" if flags else ""
            print(
                f"  [{idx}] {item.get('product_description')!r}\n"
                f"       baseline_sku={base_item.get('sku')!r} (score={base_item.get('match_meta', {}).get('score')}) "
                f"| attr_sku={item.get('sku')!r} (status={status}, score={meta.get('score')}, reason={reason})\n"
                f"       invoice_rate={inv_rate_after!r} | master_rate={item.get('master_rate')!r} "
                f"| top_cand={top_candidate.get('name')!r}{flag_str}"
            )
        print()


if __name__ == "__main__":
    run_batch_checks()