"""Bounded semantic reuse within one exact evidence and authorization scope."""

import math
import re
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, FiniteFloat, TypeAdapter, ValidationError

from app.providers.cache import keys
from app.providers.cache.base import Cache
from app.providers.llm.base import LLMResult

_VECTOR = TypeAdapter(Annotated[list[FiniteFloat], Field(min_length=1024, max_length=1024)])
_PREFIX = re.compile(
    r"^(please|could you tell me|can you tell me|пожалуйста|подскажите),?\s+", re.I
)


def intent(question: str) -> str:
    # Similarity alone cannot distinguish a reversal, different numbers or different names.
    # Only the polite opening may vary. Keep punctuation, identifiers, case and word order.
    return _PREFIX.sub("", question, count=1)


class Candidate(BaseModel):
    vector: list[FiniteFloat] = Field(min_length=1024, max_length=1024)
    result: LLMResult


def near(left: list[float], right: list[float]) -> bool:
    product = math.sumprod(left, right)
    norm = math.hypot(*left) * math.hypot(*right)
    return norm > 0 and math.isfinite(norm) and product >= 0.985 * norm


async def lookup(
    cache: Cache, key: str, workspace: UUID, model: str, question: str
) -> tuple[list[float] | None, LLMResult | None]:
    raw = await cache.get(keys.embedding(workspace, model, 1024, question, query=True))
    if not raw:
        return None, None
    try:
        vector = _VECTOR.validate_json(raw)
        saved = await cache.get(key)
        if saved:
            candidate = Candidate.model_validate_json(saved)
            if near(vector, candidate.vector):
                return vector, candidate.result
    except ValidationError:
        return None, None
    return vector, None
