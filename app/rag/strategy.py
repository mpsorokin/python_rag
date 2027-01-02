"""Conservative, opt-in choices for search and answer generation."""

import re

from app.rag.identifiers import find_identifiers

_COMPARE = re.compile(
    r"\b(compare|versus|vs|differences?|contrast|сравни\w*|разниц\w*|отлич\w*)\b", re.I
)


def complex_question(question: str) -> bool:
    return bool(_COMPARE.search(question) or question.count("?") > 1 or len(question.split()) >= 30)


def adaptive_k(query: str, maximum: int, context: int) -> int:
    if complex_question(query):
        return maximum
    if find_identifiers(query):
        return min(maximum, context)
    return min(maximum, max(context, (maximum + 1) // 2))
