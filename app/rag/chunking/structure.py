from collections.abc import Iterator, Sequence

from app.rag.chunking.base import Chunk, section_title
from app.rag.chunking.window import SEPARATOR, SlidingChunker
from app.rag.loaders.base import Block
from app.rag.tokens import count_tokens


class StructureChunker:
    """Pack whole paragraphs, tables and listings of one section into chunks.

    Only a block that exceeds the limit on its own is split, using a sliding window.
    """

    def __init__(self, size: int, overlap: int) -> None:
        self._size = size
        self._window = SlidingChunker(size, overlap)

    def split(self, blocks: Sequence[Block]) -> Iterator[Chunk]:
        pending: list[Block] = []
        pending_tokens = 0
        for block in blocks:
            tokens = count_tokens(block.text)
            only_headings = all(item.kind == "heading" for item in pending)
            if pending and not self._same_section(pending[-1], block, only_headings):
                yield from self._emit(pending)
                pending, pending_tokens = [], 0
            elif pending and pending_tokens + tokens > self._size:
                if not only_headings:
                    yield from self._emit(pending)
                    pending, pending_tokens = [], 0
                elif tokens <= self._size:
                    # Keep the block whole. Its headings are still stored in section_title.
                    pending, pending_tokens = [], 0
            pending.append(block)
            # One extra token accounts for the separator.
            pending_tokens += tokens + 1
        if pending:
            yield from self._emit(pending)

    @staticmethod
    def _same_section(previous: Block, block: Block, only_headings: bool) -> bool:
        path = previous.section_path
        if only_headings:
            # Attach a heading without its own text to the first subsection.
            return block.section_path[: len(path)] == path
        return block.section_path == path and block.kind != "heading"

    def _emit(self, blocks: list[Block]) -> Iterator[Chunk]:
        content = SEPARATOR.join(block.text for block in blocks)
        tokens = count_tokens(content)
        if tokens > self._size:
            yield from self._window.split(blocks)
            return
        yield Chunk(
            content=content,
            token_count=tokens,
            page=blocks[0].page,
            page_end=blocks[-1].page,
            section_title=section_title(blocks[-1].section_path),
        )
