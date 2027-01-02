"""Replay keyword trials offline. --generate bills MiniMax and --hyde bills embeddings."""

import argparse
import asyncio
import json
from contextlib import aclosing
from decimal import Decimal
from pathlib import Path
from statistics import mean

import httpx
from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from app.core.config import DEFAULT_LLM_MODEL, Settings, get_settings
from app.db.session import create_engine, create_session_factory
from app.modules.search.schemas import SearchFilters
from app.providers.llm.base import GenerationOptions, StopReason
from app.providers.llm.factory import create_provider
from app.rag.embeddings import create_embeddings
from app.rag.evaluation import EvalQuestion, load_questions, recall_at_k, reciprocal_rank, supports
from app.rag.expansion import Plan, messages
from app.rag.retrieval.hybrid import merge_queries
from app.rag.retrieval.keyword import KeywordRetriever
from app.rag.retrieval.vector import VectorRetriever
from scripts.quick_eval import DATASET, Evaluation
from tests.database import temporary_database

LIMIT = Decimal("0.10")


async def generate(questions: list[EvalQuestion], path: Path) -> None:
    service = create_provider(get_settings(), DEFAULT_LLM_MODEL)
    if service is None:
        raise SystemExit("Set MINIMAX_API_KEY")
    options = GenerationOptions("medium", 512, 2048, json_object=True)
    # Reserve every call at its upper bound. SDK retries are disabled.
    maximum = sum(service.max_cost(messages(q.question), options) for q in questions)
    if not 0 < maximum <= LIMIT:
        raise SystemExit(f"Run would reserve USD {maximum}")
    spent = Decimal(0)
    print(f"Reserved at most USD {maximum}")
    async with aclosing(service):
        with path.open("x", encoding="utf-8") as file:
            for q in questions:
                result = await service.generate(messages(q.question), options)
                spent += result.cost_usd
                try:
                    plan = Plan.model_validate_json(result.text)
                except ValidationError:
                    plan = None
                if result.stop_reason != StopReason.END:
                    plan = None
                row = {
                    "id": q.id,
                    "question": q.question,
                    "cost": str(result.cost_usd),
                    "plan": plan.model_dump() if plan else None,
                }
                print(json.dumps(row, ensure_ascii=False), file=file, flush=True)
                print(q.id, "ok" if plan else "fallback", spent, flush=True)


async def compare(
    settings: Settings, questions: list[EvalQuestion], path: Path, check: bool, hyde: bool
) -> None:
    data = await asyncio.to_thread(path.read_text, encoding="utf-8")
    rows = [json.loads(line) for line in data.splitlines()]
    engine = create_engine(settings)
    scores: dict[str, list[tuple[float, float]]] = {}
    try:
        sessions = create_session_factory(engine)
        async with httpx.AsyncClient() as http:
            trial = Evaluation(settings, sessions, http)
            await trial.prepare({p.name: p.read_bytes() for p in (DATASET / "corpus").glob("*.md")})
            retriever = KeywordRetriever(sessions)
            vector = (
                VectorRetriever(sessions, create_embeddings(settings, http, sessions))
                if hyde
                else None
            )
            for q, row in zip(questions, rows, strict=True):
                if (q.id, q.question) != (row["id"], row["question"]):
                    raise SystemExit("Plan does not match the mini dataset")
                plan = Plan.model_validate(row["plan"]) if row["plan"] else None
                variants: dict[str, list[str]] = {
                    "keyword": [q.question],
                    "multi": [q.question, *(plan.alternatives if plan else [])],
                    "parts": [q.question, *(plan.parts if plan else [])],
                    "hypothesis-keywords": [q.question, *([plan.hypothesis] if plan else [])],
                }
                if vector:
                    variants["vector"] = [q.question]
                    variants["hyde"] = [plan.hypothesis if plan else q.question]
                for name, queries in variants.items():
                    search = vector if vector and name in {"vector", "hyde"} else retriever
                    rankings = []
                    for query in dict.fromkeys(queries):
                        found = await search.search(trial.context, query, SearchFilters(), 20)
                        rankings.append(found)
                    ordered = (
                        merge_queries(rankings, 20).hits if len(rankings) > 1 else rankings[0].hits
                    )
                    relevant = [
                        {
                            i
                            for i, hit in enumerate(ordered, 1)
                            if supports(item, hit.filename, hit.content)
                        }
                        for item in q.evidence
                    ]
                    scores.setdefault(name, []).append(
                        (recall_at_k(relevant, 5), reciprocal_rank(relevant))
                    )
        for name, values in scores.items():
            recall, mrr = zip(*values, strict=True)
            print(name, len(values), f"Recall@5={mean(recall):.4f} MRR@20={mean(mrr):.4f}")
            floors = {"keyword": (0.72, 0.6574), "multi": (1.0, 0.88)}
            if check and name in floors:
                min_recall, min_mrr = floors[name]
                if len(values) != 25 or mean(recall) < min_recall or round(mean(mrr), 4) < min_mrr:
                    raise SystemExit(f"Retrieval regression in {name}")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", type=Path)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--hyde", action="store_true", help="Bill embeddings for vector and HyDE")
    args = parser.parse_args()
    questions = [q for q in load_questions(DATASET / "questions.jsonl") if q.answerable]
    if args.generate:
        asyncio.run(generate(questions, args.plans))
    with temporary_database() as settings:
        if args.hyde:
            provider = get_settings().embedding_provider
            key = settings.openai_api_key if provider == "openai" else settings.voyage_api_key
            if provider == "fake" or not key.get_secret_value().strip():
                parser.error("--hyde requires configured OpenAI or Voyage embeddings")
            settings = settings.model_copy(update={"embedding_provider": provider})
        config = Config("alembic.ini")
        config.attributes["database_url"] = settings.database_url
        command.upgrade(config, "head")
        asyncio.run(compare(settings, questions, args.plans, args.check, args.hyde))


if __name__ == "__main__":
    main()
