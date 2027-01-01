from bisect import bisect_right
from collections.abc import Iterator, Sequence
from itertools import accumulate

from app.rag.chunking.base import Chunk, section_title
from app.rag.loaders.base import Block
from app.rag.tokens import count_tokens, token_offsets

SEPARATOR = "\n\n"


class SlidingChunker:
    """Windows of `size` tokens that share `overlap` tokens with the previous window."""

    def __init__(self, size: int, overlap: int) -> None:
        if not 0 <= overlap < size:
            raise ValueError("overlap must be non-negative and smaller than size")
        self._size = size
        self._overlap = overlap

    def split(self, blocks: Sequence[Block]) -> Iterator[Chunk]:
        text = SEPARATOR.join(block.text for block in blocks)
        starts = list(accumulate((len(b.text) + len(SEPARATOR) for b in blocks), initial=0))[:-1]
        for begin, end, tokens in self._windows(text):
            content = text[begin:end]
            if not content.strip():
                continue
            # Ignore leading and trailing whitespace when attributing a page and a section.
            first = begin + len(content) - len(content.lstrip())
            last = begin + len(content.rstrip()) - 1
            block = blocks[bisect_right(starts, first) - 1]
            yield Chunk(
                content=content,
                token_count=tokens,
                page=block.page,
                page_end=blocks[bisect_right(starts, last) - 1].page,
                section_title=section_title(block.section_path),
            )

    def _windows(self, text: str) -> Iterator[tuple[int, int, int]]:
        """Character ranges with token counts. Cuts never fall inside a character."""
        offsets = token_offsets(text)
        total = len(offsets) - 1
        start = 0
        while start < total:
            end = min(start + self._size, total)
            # A rare character can take several tokens. Keep at least one in the window.
            while offsets[end] == offsets[start]:
                end += 1
            # A fragment may encode into more tokens than it had inside the full text.
            while (
                tokens := count_tokens(text[offsets[start] : offsets[end]])
            ) > self._size and offsets[end - 1] > offsets[start]:
                end -= 1
            yield offsets[start], offsets[end], tokens
            if end == total:
                return
            following = max(end - self._overlap, start + 1)
            while offsets[following] == offsets[start]:
                following += 1
            start = following


class FixedChunker(SlidingChunker):
    """Baseline: consecutive windows without overlap."""

    def __init__(self, size: int) -> None:
        super().__init__(size, overlap=0)
