import csv
from io import StringIO

from app.rag.errors import IngestionError
from app.rag.loaders.base import Block
from app.rag.loaders.text import decode_text


def load_csv(data: bytes) -> list[Block]:
    text = decode_text(data)
    try:
        # Detect only on the first record. A quoted value can span several physical lines.
        first = StringIO(text).readline(65536)
        delimiter = max(",;\t", key=lambda char: len(next(csv.reader([first], delimiter=char))))
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
        headers = [name.strip() for name in next(reader)]
        if not headers or not all(headers) or len(headers) != len(set(headers)):
            raise ValueError
        blocks: list[Block] = []
        size = 0
        for number, row in enumerate(reader, 2):
            if not row:
                continue
            content = "\n".join(f"{h}: {v}" for h, v in zip(headers, row, strict=True))
            # Repeated headers can otherwise expand a small upload by orders of magnitude.
            size += len(content)
            if size > 32_000_000 or len(blocks) >= 50_000:
                raise IngestionError("csv_too_large", "Too many rows or repeated column labels")
            blocks.append(Block(content, section_path=(f"Row {number}",), kind="pre"))
        return blocks
    except (csv.Error, StopIteration, ValueError) as exc:
        raise IngestionError("invalid_csv", "Check CSV headers, quoting and column counts") from exc
