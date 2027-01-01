"""Small documents generated in memory."""

from io import BytesIO

import docx
import pymupdf


def make_pdf(pages: list[list[tuple[float, str]]], *, password: str | None = None) -> bytes:
    """Each page is a list of (vertical position, text). A4 is 842 points high."""
    with pymupdf.open() as document:
        for lines in pages:
            page = document.new_page()
            for y, text in lines:
                page.insert_text((72, y), text)
        if password is None:
            data = document.tobytes()
        else:
            data = document.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password
            )
    assert isinstance(data, bytes)
    return data


def make_docx() -> bytes:
    document = docx.Document()
    document.add_heading("Руководство", level=1)
    document.add_heading("Установка", level=2)
    document.add_paragraph("Запустите установщик.")
    table = document.add_table(rows=2, cols=2)
    for cell, text in zip(table._cells, ("Порт", "Сервис", "5432", "PostgreSQL"), strict=True):
        cell.text = text
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
