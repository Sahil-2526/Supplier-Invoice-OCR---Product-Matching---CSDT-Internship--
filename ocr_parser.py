from typing import Iterable, Any, List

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
