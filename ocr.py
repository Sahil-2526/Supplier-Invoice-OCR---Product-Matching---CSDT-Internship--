import io
import cv2
import easyocr
import fitz
import numpy as np
from PIL import Image

def preprocess_for_ocr(img_rgb: np.ndarray) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    if w < 1600:
        scale = 1600 / w
        img_rgb = cv2.resize(img_rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    denoised = cv2.fastNlMeansDenoising(enhanced, h=7)

    kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
    sharpened = cv2.filter2D(denoised, -1, kernel)
    return sharpened


def merge_ocr_boxes_to_lines(results, y_tol_ratio: float = 0.6):
    boxes = []
    for bbox, text, conf in results:
        text = str(text).strip()
        if not text:
            continue
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        boxes.append({
            "text": text,
            "conf": float(conf),
            "cx": sum(xs) / len(xs),
            "cy": sum(ys) / len(ys),
            "h": max(max(ys) - min(ys), 10.0),
        })

    boxes.sort(key=lambda b: b["cy"])

    rows = []
    for box in boxes:
        placed = False
        for row in rows:
            row_cy = sum(b["cy"] for b in row) / len(row)
            tol = max(box["h"], row[0]["h"]) * y_tol_ratio
            if abs(box["cy"] - row_cy) <= tol:
                row.append(box)
                placed = True
                break
        if not placed:
            rows.append([box])

    merged_lines = []
    for row in rows:
        row.sort(key=lambda b: b["cx"])
        line_text = " ".join(b["text"] for b in row)
        line_conf = min(b["conf"] for b in row)
        merged_lines.append((line_text, line_conf))

    return merged_lines


def extract_lines_from_file(file_path: str, reader=None):
    if reader is None:
        reader = easyocr.Reader(["en"])

    if file_path.lower().endswith(".pdf"):
        doc = fitz.open(file_path)
        pix = doc[0].get_pixmap(dpi=300)
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
        doc.close()
    else:
        img = Image.open(file_path).convert("RGB")

    processed = preprocess_for_ocr(np.array(img))
    results = reader.readtext(
        processed,
        mag_ratio=1.5,
        contrast_ths=0.05,
        adjust_contrast=0.7,
        low_text=0.3,
    )
    return merge_ocr_boxes_to_lines(results)


if __name__ == "__main__":
    reader = easyocr.Reader(["en"])
    lines = extract_lines_from_file("data/invoices/photos/invoice_4.jpeg", reader)
    for text, conf in lines:
        print(f"Text: {text} | Confidence: {conf:.2f}")