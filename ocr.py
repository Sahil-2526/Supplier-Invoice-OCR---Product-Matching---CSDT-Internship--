import easyocr
import fitz
import numpy as np
from PIL import Image
import io

# Initializing OCR reader
reader = easyocr.Reader(['en'])

# Path
pdf_path = "data/invoices/photos/invoice_4.jpeg"

# Opening Invoice and select 1st page 
doc = fitz.open(pdf_path) 
page = doc[0] 

# Convert page to image ( page --> pixel data --> png formatted bytes --> file-like object )
pix = page.get_pixmap(dpi=200) 
img = Image.open(io.BytesIO(pix.tobytes("png"))) 
img_array = np.array(img) 

# List of list file data [[location, text, confidence]]
results = reader.readtext(img_array)

for result in results:
    text = result[1]
    confidence = result[2]

    print(f"Text: {text} | Confidence: {confidence:.2f}")

doc.close()