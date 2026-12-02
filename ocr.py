import easyocr
import fitz
import numpy as np
from PIL import Image
import io

reader = easyocr.Reader(['en'])
pdf_path = "data/invoices/invoice_1.pdf"
doc = fitz.open(pdf_path) 
page = doc[0] 
pix = page.get_pixmap(dpi=200) 
img = Image.open(io.BytesIO(pix.tobytes("png"))) 
img_array = np.array(img) 

results = reader.readtext(img_array)

for result in results:
    text = result[1]
    confidence = result[2]

    print(f"Text: {text} | Confidence: {confidence:.2f}")

doc.close()