"""Support tabular data, OCR jobs and image sources."""

from alembic import op

revision = "0010"
down_revision = "0009"

_ORIGINAL = "'txt', 'markdown', 'pdf', 'docx', 'html'"


def _formats(values: str) -> None:
    op.drop_constraint("format", "documents", type_="check")
    op.create_check_constraint("format", "documents", f"format IN ({values})")


def upgrade() -> None:
    _formats(_ORIGINAL + ", 'csv', 'pdf_ocr', 'png', 'jpeg'")


def downgrade() -> None:
    # Refuse a downgrade while the old version cannot read existing documents.
    _formats(_ORIGINAL)
