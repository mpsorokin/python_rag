from app.rag.loaders.base import DocumentFormat, DocumentLoader
from app.rag.loaders.csv_rows import load_csv
from app.rag.loaders.docx import load_docx
from app.rag.loaders.html import load_html
from app.rag.loaders.markdown import load_markdown
from app.rag.loaders.pdf import load_ocr, load_pdf
from app.rag.loaders.text import load_text

LOADERS: dict[DocumentFormat, DocumentLoader] = {
    DocumentFormat.TXT: load_text,
    DocumentFormat.MARKDOWN: load_markdown,
    DocumentFormat.PDF: load_pdf,
    DocumentFormat.DOCX: load_docx,
    DocumentFormat.HTML: load_html,
    DocumentFormat.CSV: load_csv,
    DocumentFormat.PDF_OCR: load_ocr,
    DocumentFormat.PNG: load_ocr,
    DocumentFormat.JPEG: load_ocr,
}
