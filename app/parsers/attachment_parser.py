import io
import pdfplumber
import pandas as pd
import docx

def parse_pdf(data: bytes) -> str:
    text = ""
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            if page.extract_text():
                text += page.extract_text() + "\n"
    return text

def parse_docx(data: bytes) -> str:
    file = io.BytesIO(data)
    doc = docx.Document(file)
    return "\n".join([p.text for p in doc.paragraphs])

def parse_excel(data: bytes) -> str:
    file = io.BytesIO(data)
    df = pd.read_excel(file)
    return df.to_csv(index=False)

def parse_csv(data: bytes) -> str:
    file = io.BytesIO(data)
    df = pd.read_csv(file)
    return df.to_csv(index=False)
