"""Give complementary passages a chance within a small hybrid context window."""

import re
from collections import Counter
from collections.abc import Sequence

from app.modules.search.schemas import SearchHit

VERSION = "coverage-v1"
_CODE = re.compile(r"\b[a-zа-яё]{2,}-?\d+\b", re.I)
_BOUNDARY = re.compile(r"\s(?:и|а также|and|versus|vs\.?)\s+|[?;]\s*", re.I)
_WORD = re.compile(r"\w+(?:[./:-]\w+)*")
_FILLER = frozenset(
    "какой какая какие какое каков какова кто что где когда сколько через после при для над "  # noqa: SIM905
    "чего чем или как what when who where which whose how many does the and with are for".split()
)


def _terms(text: str) -> set[str]:
    # Approximate inflections in article titles. Keep technical identifiers intact.
    terms = set()
    for word in _WORD.findall(text.casefold().replace("ё", "е")):
        if word in _FILLER or len(word) < 3:
            continue
        terms.add(word[:5] if word.isalpha() and "а" <= word[0] <= "я" else word)
    return terms


def _fields(hits: list[SearchHit]) -> list[tuple[set[str], set[str]]]:
    return [
        (_terms(h.content[:4000]), _terms(h.filename + " " + (h.section_title or ""))) for h in hits
    ]


def focus(query: str, hits: list[SearchHit]) -> list[SearchHit]:
    """For a single code lookup, keep direct evidence and new details from its document."""
    codes = {code.casefold() for code in _CODE.findall(query)}
    if len(codes) != 1 or not hits:
        return hits
    terms = _terms(query) - codes
    parts = [_terms(p) - codes for p in _BOUNDARY.split(query) if p.strip()]
    if len(parts) > 1:
        # A code can apply to just one clause. Require independent matches on
        # the other words in every clause before treating it as a shared code.
        if len(parts) > 3:
            return hits
        fields = _fields(hits)
        matched = []
        for part in parts:
            best = _best(part, hits, fields)
            if not best or not codes <= _terms(best.content) or best in matched:
                return hits
            matched.append(best)
        if hits[0] not in matched or not any(h.ranks.keyword == 1 for h in matched):
            return hits
        return matched + [
            hit
            for hit, (body, _) in zip(hits, fields, strict=True)
            if hit not in matched and codes <= body and terms & body
        ]
    first = hits[0]
    primary = _terms(first.content)
    # Avoid narrowing a weak match, a bare reference, or a request for multiple facts.
    if not codes <= primary or not terms & primary or first.ranks.keyword != 1:
        return hits
    selected = [first]
    for hit in hits[1:]:
        words = _terms(hit.content)
        if (codes <= words and terms & words) or (
            hit.document_id == first.document_id and (terms - primary) & words
        ):
            selected.append(hit)
    return selected


def cover(query: str, hits: list[SearchHit], window: int) -> list[SearchHit]:
    """Promote within the authorized pool. Preserve first hit, scores and stage ranks."""
    if len(hits) < 2 or window < 2:
        return hits
    parts = [terms for part in _BOUNDARY.split(query, maxsplit=3) if (terms := _terms(part))]
    chosen = [hits[0]]
    if len(parts) > 1:
        # Keep a representative for each subject. Titles help distinguish a primary
        # source from passing references. Ties keep the original fusion order.
        fields = _fields(hits)
        for part in parts[:3]:
            if len(chosen) >= window:
                break
            candidate = _best(part, hits, fields)
            if candidate and candidate not in chosen:
                chosen.append(candidate)

    # Repeated rows from a single table can displace a strong semantic result.
    # Reserve at most one slot, and only for a document missing from the window.
    front = hits[:window]
    counts = Counter(h.document_id for h in front)
    if len(chosen) < window and max(counts.values()) > len(front) // 2:
        alternatives = [
            h
            for h in hits[window:]
            if h.document_id not in counts
            and h.ranks.vector is not None
            and h.ranks.vector <= window
        ]
        if alternatives:
            alternative = min(alternatives, key=lambda h: h.ranks.vector or 0)
            if alternative not in chosen:
                chosen.append(alternative)

    if chosen == hits[: len(chosen)]:
        return hits
    selected = {h.chunk_id for h in chosen}
    ordered = [*chosen, *(h for h in hits if h.chunk_id not in selected)]
    return [h.model_copy(update={"rank": rank}) for rank, h in enumerate(ordered, 1)]


def _best(
    part: set[str], hits: Sequence[SearchHit], fields: Sequence[tuple[set[str], set[str]]]
) -> SearchHit | None:
    best = None
    maximum = 0.0
    for hit, (body, title) in zip(hits, fields, strict=True):
        if not part & body:
            continue
        # Discount weak matches far down the list. A title alone cannot win.
        score = (len(part & body) + len(part & title)) / (1 + (hit.rank - 1) / 20)
        if score > maximum:
            best, maximum = hit, score
    return best
