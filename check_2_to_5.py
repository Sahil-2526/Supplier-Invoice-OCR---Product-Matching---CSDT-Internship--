
from ocr_parser import (
    parse_number,
    extract_supplier_name,
    extract_invoice_number,
    extract_invoice_date,
    OCRLine
)


def check_invoice():

    lines = [
        OCRLine("Shree Balaji Paint", 0.95),
        OCRLine("Invoice No: SBP/2026/101", 0.71),
        OCRLine("Date: 04 Dec 2026", 0.90),
        OCRLine("Total: Rs. 5,000.00", 0.96)
    ]

    text = "Total: Rs. 5,000.00"

    number = parse_number(text)
    supplier, supplier_conf = extract_supplier_name(lines)
    invoice_num, invoice_num_conf = extract_invoice_number(lines)
    invoice_date, date_conf = extract_invoice_date(lines)

    assert number == 5000.00, "Number parsing failed"
    assert supplier == "Shree Balaji Paint", "Supplier name parsing failed"
    assert supplier_conf == 0.95, "Supplier confidence failed"
    assert invoice_num == "SBP/2026/101", "Invoice number parsing failed"
    assert invoice_num_conf == 0.71, "Invoice number confidence failed"
    assert invoice_date == "2026-12-04", "Invoice date parsing failed"
    assert date_conf == 0.90, "Date confidence failed"

    return True


print(check_invoice())
