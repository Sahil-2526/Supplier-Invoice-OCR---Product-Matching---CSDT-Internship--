from ocr_parser import OCRLine, normalize_ocr_lines


def main() -> None:
    sample_easyocr_lists = [
        [[[10, 12], [220, 12], [220, 38], [10, 38]], "  Shree Balaji   Paint  ", 0.95],
        [[[10, 45], [180, 45], [180, 70], [10, 70]], "Invoice No: PUR-004012", 0.71],
        [[[10, 78], [120, 78], [120, 100], [10, 100]], "   ", 0.99],
        [[[10, 105], [200, 105], [200, 130], [10, 130]], "Date: 02 Dec 2026", None],
    ]

    lines = normalize_ocr_lines(sample_easyocr_lists, default_confidence=0.9)

    assert (
        all(isinstance(item, OCRLine) for item in lines)
        and len(lines) == 3
        and lines[0].text == "Shree Balaji Paint"
        and lines[0].confidence == 0.95
        and lines[1].confidence == 0.71
        and lines[2].confidence == 0.9
    ), "OCR Normalization Failed"

    for idx, line in enumerate(lines):
        print(f"[{idx}] {line.text!r} -> conf={line.confidence}")
    print("OCR Normalization Success")


if __name__ == "__main__":
    main()