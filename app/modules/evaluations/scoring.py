"""Measure the same streamed response and retrieved passages the user would see."""

import json
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.core.config import Effort
from app.modules.evaluations.config import JUDGE_PROMPT, Question
from app.modules.search.schemas import AnswerStatus, AskResponse, RetrievalResponse
from app.providers.llm.base import GenerationOptions, LLMResult, Message
from app.providers.llm.errors import LLMError
from app.rag.citations import check_citations
from app.rag.context import Context
from app.rag.evaluation import ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank
from app.rag.generation import LLMService
from app.rag.prompts import load_prompt
from app.rag.retrieval.service import Retrieved

type Metrics = dict[str, float | None]


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    faithful: bool
    relevant: bool
    supported_ids: list[int]


@dataclass
class Trace:
    start: float
    ttft: float | None = None
    found: RetrievalResponse = field(init=False)
    context: Context = field(init=False)
    raw: str = field(init=False)

    async def emit(self, event: str, data: dict[str, object]) -> None:
        if event == "token" and data.get("text") and self.ttft is None:
            self.ttft = (perf_counter() - self.start) * 1000

    def capture(self, retrieved: Retrieved, context: Context, result: LLMResult | None) -> None:
        self.found = retrieved.response
        self.context = context
        self.raw = result.text if result else ""


def retrieval_metrics(
    found: RetrievalResponse, labels: list[set[UUID]]
) -> tuple[Metrics, dict[str, Any]]:
    ranks = [{hit.rank for hit in found.items if hit.chunk_id in ids} for ids in labels]
    details = {
        "hits": [[h.filename, h.chunk_index] for h in found.items],
        "evidence_ranks": [sorted(group) for group in ranks],
        "degraded": found.degraded,
        "rewrite": found.rewritten_query,
        "timings_ms": found.timings_ms.model_dump(),
    }
    return {
        "recall5": recall_at_k(ranks, 5) if ranks else None,
        "precision5": precision_at_k(ranks, 5) if ranks else None,
        "mrr": reciprocal_rank(ranks) if ranks else None,
        "ndcg5": ndcg_at_k(ranks, 5, len(set().union(*labels))) if ranks else None,
        "retrieval_ms": found.timings_ms.total,
    }, details


def abstention(answerable: bool, refused: bool) -> Metrics:
    return {
        "abstention": float(refused != answerable),
        "false_refusal": float(refused) if answerable else None,
        "false_answer": float(not refused) if not answerable else None,
    }


def citation_accuracy(cited: set[int], invalid: int, supported: list[int]) -> float:
    # Each valid ID must support every claim citing it. Nonexistent markers always fail.
    return len(cited.intersection(supported)) / max(1, len(cited) + invalid)


async def grade(
    question: Question,
    answer: AskResponse,
    trace: Trace,
    judge: LLMService,
    workspace_id: UUID,
    effort: Effort,
) -> tuple[Metrics, dict[str, Any]]:
    refused = answer.status == AnswerStatus.INSUFFICIENT_CONTEXT
    metrics = abstention(question.answerable, refused)
    metrics.update(ttft_ms=trace.ttft, latency_ms=answer.latency_ms)
    checked = check_citations(trace.raw, {s.source_id for s in trace.context.sources})
    details: dict[str, Any] = {
        "answer": answer.answer,
        "status": answer.status,
        "context": trace.context.text,
        "context_tokens": trace.context.tokens,
        "invalid_citations": checked.invalid,
        "cited": checked.cited,
        "raw": trace.raw,
    }
    if refused:
        if checked.invalid:
            metrics["citation_accuracy"] = 0
        return metrics, details
    prompt = load_prompt(JUDGE_PROMPT)
    payload = json.dumps(
        {
            "question": question.question,
            "reference": question.expected_answer,
            "answer": answer.answer,
            "context": trace.context.text,
            "cited": checked.cited,
        },
        ensure_ascii=False,
    )
    try:
        verdict = await judge.generate_json(
            Verdict,
            workspace_id,
            "judge",
            [Message("system", prompt.text), Message("user", payload)],
            GenerationOptions(
                effort=effort, answer_tokens=400, reasoning_tokens=2000, json_object=True
            ),
            prompt_version=prompt.version,
        )
    except LLMError as error:
        details["judge_error"] = error.code
        return metrics, details
    details["verdict"] = verdict.model_dump()
    metrics.update(
        faithfulness=float(verdict.faithful),
        relevance=float(verdict.relevant),
        citation_accuracy=citation_accuracy(
            set(checked.cited), checked.invalid, verdict.supported_ids
        ),
    )
    return metrics, details
