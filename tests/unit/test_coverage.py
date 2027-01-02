from uuid import uuid4

import pytest

from app.core.config import TokenBudget
from app.modules.search.schemas import SearchHit, StageRanks
from app.rag.context import ContextBuilder
from app.rag.pipeline import ANSWER_PROMPT, ANSWER_PROMPT_RU, SINGLE_DOCUMENT_PROMPT_RU
from app.rag.prompts import Prompt, load_prompt
from app.rag.retrieval.coverage import cover, focus


def candidate(rank: int, text: str, name: str, vector: int | None = None) -> SearchHit:
    return SearchHit(
        chunk_id=uuid4(),
        document_id=uuid4(),
        filename=name,
        chunk_index=rank,
        content=text,
        token_count=12,
        page_number=None,
        section_title=None,
        metadata={},
        score=1 / rank,
        rank=rank,
        ranks=StageRanks(fused=rank, vector=vector),
    )


@pytest.mark.parametrize(
    "query",
    [
        "Which team owns billing and which team owns shipping?",
        "Кто отвечает за оплату и кто отвечает за доставку?",
    ],
)
def test_preserves_best_and_brings_in_second_subject(query: str) -> None:
    hits = [
        candidate(1, "Billing team / команда оплаты", "billing.md"),
        candidate(2, "Billing terms / условия оплаты", "billing.csv"),
        candidate(3, "FAQ", "shipping.md"),
        candidate(4, "Shipping team / команда доставки", "shipment.md"),
    ]
    result = cover(query, hits, 2)
    assert [h.chunk_id for h in result] == [hits[i].chunk_id for i in (0, 3, 1, 2)]
    assert [h.rank for h in result] == [1, 2, 3, 4]
    assert result[1].ranks.fused == 4
    assert result[1].score == hits[3].score
    assert hits[3].rank == 4


def test_repeated_chunks_can_yield_a_slot_to_another_document() -> None:
    first = candidate(1, "Office schedule", "office.csv", 1)
    repeated = [first.model_copy(update={"chunk_id": uuid4(), "rank": i}) for i in (2, 3)]
    weak = candidate(4, "Weekly rotation", "rota.txt", 20)
    other = candidate(5, "Staff schedule", "rota.md", 2)
    hits = [first, *repeated, weak, other]
    assert cover("Schedule", hits, 3)[1].chunk_id == other.chunk_id
    assert cover("Schedule", hits[:-1], 3) == hits[:-1]
    assert cover("Schedule", hits, 1) is hits
    assert cover("Schedule", [], 5) == []


def test_one_document_can_still_answer_multiple_parts() -> None:
    first = candidate(1, "Bronze plan", "plans.md")
    hits = [
        first,
        candidate(2, "Silver plan", "other.md"),
        candidate(3, "Gold plan", "plans.md").model_copy(update={"document_id": first.document_id}),
    ]
    assert cover("Bronze and gold", hits, 2)[1].chunk_id == hits[2].chunk_id


def test_focus_keeps_code_matches_and_distinct_details() -> None:
    first = candidate(1, "NET-421 retry", "errors.md")
    first.ranks.keyword = 1
    extra = candidate(2, "Backoff details", "errors.md").model_copy(
        update={"document_id": first.document_id}
    )
    other = candidate(3, "NET-4210 retry", "other.md")
    same = candidate(4, "net-421 backoff calculation", "manual.md")
    hits = [first, extra, other, same]
    assert focus("NET-421 retry backoff", hits) == [first, extra, same]
    first.ranks.keyword = 2
    assert focus("NET-421 retry backoff", hits) is hits


@pytest.mark.parametrize(
    "query",
    [
        "NET-421",
        "NET-421 backoff",
        "NET-422 retry",
        "NET-421 retry and timeout",
        "NET-421 retry? Who owns it?",
        "NET-421 retry vs NET-422",
    ],
)
def test_focus_preserves_broad_or_ambiguous_searches(query: str) -> None:
    first = candidate(1, "NET-421 retry", "errors.md")
    first.ranks.keyword = 1
    hits = [first, candidate(2, "NET-422 backoff", "guide.md")]
    assert focus(query, hits) is hits
    assert focus(query, []) == []


def test_shared_code_requires_separate_evidence_for_every_clause() -> None:
    expiry = candidate(1, "NET-421 expiry", "guide.md")
    retry = candidate(2, "NET-421 retry", "errors.md")
    retry.ranks.keyword = 1
    unrelated = candidate(3, "NET-420 timeout", "timeout.md")
    hits = [expiry, retry, unrelated]
    assert focus("NET-421 retry and expiry", hits) == [retry, expiry]
    assert focus("NET-421 retry and timeout", hits) is hits
    assert focus("NET-421 retry and cost", hits) is hits
    assert focus("NET-421 retry and retry", hits) is hits
    assert focus("NET-421 retry and expiry and cost and timeout", hits) is hits
    retry.ranks.keyword = 2
    assert focus("NET-421 retry and expiry", hits) is hits


@pytest.mark.parametrize("version", [ANSWER_PROMPT, ANSWER_PROMPT_RU, SINGLE_DOCUMENT_PROMPT_RU])
def test_multilingual_prompts_fit_with_history(version: str) -> None:
    prompt = load_prompt(version)
    assert "INSUFFICIENT_CONTEXT" in prompt.text
    combined = Prompt(version + "+history-v1", prompt.text + "\n" + load_prompt("history-v1").text)
    ContextBuilder(TokenBudget(), combined)
