
from ocr_parser import *

lines = [
    OCRLine("Subtotal 5000", 0.95),
    OCRLine("Discount 200", 0.95),
    OCRLine("CGST 180", 0.95),
    OCRLine("SGST 180", 0.95),
    OCRLine("Grand Total 5160", 0.95)
]

print(extract_totals(lines))


test_lines = [
    "Grand Total 5000",
    "Invoice Number INV123",
    "Asian Paints 2 L 500 1000",
    "Subtotal 4500"
]

for text in test_lines:
    print(text, "->", is_summary_or_header_line(text))


line1 = OCRLine("Asian Paints 2 L 500 1000", 0.95)
line2 = OCRLine("Grand Total 1000", 0.98)
line3 = OCRLine("Berger Primer 5 L 300 1500", 0.90)

print(parse_item_line(line1, 1))
print(parse_item_line(line2, 2))
print(parse_item_line(line3, 3))


lookup = load_master_lookup("product_master.csv")
print(lookup)
