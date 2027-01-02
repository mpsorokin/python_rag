"""A dozen questions to the configured model through the whole API. Calls are billed.

Uses fictional documents, keyword search and a disposable database. Prints the stages of each
question from its rag_pipeline_completed record.
"""

import argparse
import asyncio
import json
import logging
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import numpy as np
from alembic import command
from alembic.config import Config

from app.core.config import ApiSettings, get_api_settings
from app.main import create_app, lifespan
from app.rag.ingestion import IngestionService
from tests.database import temporary_database

CORPUS = Path("datasets/eval/mini")
FIELDS = ("total_ms", "ttft_ms", "retrieval_ms", "reranking_ms", "generation_ms")


class Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == "rag_pipeline_completed":
            self.events.append(record.__dict__)


async def run(settings: ApiSettings, count: int, parallel: int) -> None:
    app = create_app(settings)
    records = Records()
    transport = httpx.ASGITransport(app)
    async with (
        lifespan(app),
        httpx.AsyncClient(transport=transport, base_url="http://test/api/v1", timeout=120) as api,
    ):
        logging.getLogger("app.rag.pipeline").addHandler(records)
        ingestion = IngestionService(
            app.state.session_factory, app.state.storage, app.state.embeddings
        )

        async def dispatch(job_id: UUID) -> None:
            await ingestion.run(job_id)

        app.state.dispatch = dispatch
        account = {"email": f"{uuid4().hex}@example.com", "password": uuid4().hex}
        (await api.post("/auth/register", json=account)).raise_for_status()
        login = (await api.post("/auth/login", json=account)).raise_for_status()
        api.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        body = {"name": "Real model", "settings": {"search_mode": "keyword"}}
        created = (await api.post("/workspaces", json=body)).raise_for_status()
        path = f"/workspaces/{created.json()['id']}"
        try:
            for file in sorted((CORPUS / "corpus").iterdir()):
                upload = {"file": (file.name, file.read_bytes())}
                (await api.post(f"{path}/documents", files=upload)).raise_for_status()
            lines = (CORPUS / "questions.jsonl").read_text(encoding="utf-8").splitlines()
            slots = asyncio.Semaphore(parallel)

            async def ask(question: str) -> None:
                async with slots:
                    response = await api.post(f"{path}/ask/stream", json={"question": question})
                    response.raise_for_status()

            await asyncio.gather(*(ask(json.loads(line)["question"]) for line in lines[:count]))
            usage = (await api.get(f"{path}/usage")).raise_for_status().json()
        finally:
            (await api.delete(path)).raise_for_status()
    for event in records.events:
        print({key: event.get(key) for key in (*FIELDS, "answer_status", "degraded", "error_code")})
    for field in FIELDS:
        values = [event[field] for event in records.events if event.get(field)]
        if values:
            p50, p95 = np.percentile(values, [50, 95])
            print(f"{field}: p50 {p50:.0f}, p95 {p95:.0f}, max {max(values):.0f}, n={len(values)}")
    print("usage", usage["total"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=int, default=12)
    parser.add_argument("--parallel", type=int, default=2)
    args = parser.parse_args()
    real = get_api_settings()
    with temporary_database() as disposable:
        configured = disposable.model_copy(
            update={
                "llm_answer_model": real.llm_answer_model,
                "llm_utility_model": real.llm_utility_model,
            }
        )
        config = Config("alembic.ini")
        config.attributes["database_url"] = disposable.database_url
        command.upgrade(config, "head")
        asyncio.run(run(configured, args.questions, args.parallel))
