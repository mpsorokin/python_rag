FROM ghcr.io/astral-sh/uv:0.11.7 AS uv

FROM python:3.12-slim AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
# Bundle the tokenizer vocabulary. Otherwise the first ingestion job downloads it.
ENV TIKTOKEN_CACHE_DIR=/srv/.tiktoken
RUN .venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-eng tesseract-ocr-rus \
    && rm -rf /var/lib/apt/lists/*
ENV TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata
RUN useradd --system --uid 10001 --no-create-home app
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENV TIKTOKEN_CACHE_DIR=/srv/.tiktoken
WORKDIR /srv
COPY --from=builder /srv/.venv .venv
COPY --from=builder /srv/.tiktoken .tiktoken
COPY app app
COPY scripts scripts
COPY datasets/eval/v1 datasets/eval/v1
COPY alembic.ini .
COPY migrations migrations
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
