from itertools import pairwise

import pytest

from app.rag.chunking.base import Chunk, ChunkStrategy
from app.rag.chunking.registry import create_chunker
from app.rag.loaders.base import Block
from app.rag.tokens import count_tokens, encode

CYRILLIC = "Съешь ещё этих мягких французских булок, да выпей же чаю. "
STRATEGIES = list(ChunkStrategy)


def split(
    strategy: ChunkStrategy, blocks: list[Block], size: int = 32, overlap: int = 8
) -> list[Chunk]:
    return list(create_chunker(strategy, size, overlap).split(blocks))


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_empty_and_short_text(strategy: ChunkStrategy) -> None:
    assert split(strategy, []) == []
    chunks = split(strategy, [Block("Короткий текст", page=3, section_path=("A", "B"))])
    assert chunks == [Chunk("Короткий текст", count_tokens("Короткий текст"), 3, 3, "A > B")]


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("size", [1, 2, 7, 32])
@pytest.mark.parametrize(
    "text", [CYRILLIC * 20, "👩‍💻🏳️‍🌈 ꙮ" * 30, "x" * 500, "<|endoftext|> a\n\n" * 20]
)
def test_limit_holds_and_no_character_is_lost(
    strategy: ChunkStrategy, size: int, text: str
) -> None:
    chunks = split(strategy, [Block(text)], size, overlap=size // 2)
    for chunk in chunks:
        assert chunk.token_count == count_tokens(chunk.content)
        # A single character may need more tokens than a tiny limit allows.
        assert chunk.token_count <= size or len(chunk.content) == 1
        assert "\ufffd" not in chunk.content
    visible = set(text) - set(" \n")
    assert visible <= set("".join(chunk.content for chunk in chunks))
    assert chunks == split(strategy, [Block(text)], size, overlap=size // 2)


def test_fixed_chunks_restore_the_text() -> None:
    text = CYRILLIC * 20
    chunks = split(ChunkStrategy.FIXED, [Block(text)])
    assert "".join(chunk.content for chunk in chunks) == text
    assert {chunk.token_count for chunk in chunks[:-1]} == {32}


def test_sliding_overlap_is_exact() -> None:
    text = " ".join(f"word{n}" for n in range(200))
    chunks = split(ChunkStrategy.SLIDING, [Block(text)])
    for previous, current in pairwise(chunks):
        assert encode(previous.content)[-8:] == encode(current.content)[:8]
    # The last window is not a copy of the tail of the previous one.
    assert chunks[-1].token_count > 8


def test_window_takes_page_and_section_from_its_start() -> None:
    blocks = [Block("one " * 20, page=1, section_path=("A",)), Block("two " * 40, page=2)]
    chunks = split(ChunkStrategy.FIXED, blocks)
    assert [(c.page, c.page_end, c.section_title) for c in chunks] == [
        (1, 2, "A"),
        (2, 2, None),
    ]


def test_structure_respects_sections_and_attaches_empty_headings() -> None:
    blocks = [
        Block("# A", section_path=("A",), kind="heading"),
        Block("## B", section_path=("A", "B"), kind="heading"),
        Block("First.", section_path=("A", "B")),
        Block("Second.", section_path=("A", "B")),
        Block("## C", section_path=("A", "C"), kind="heading"),
        Block("Third.", section_path=("A", "C")),
    ]
    assert [(c.content, c.section_title) for c in split(ChunkStrategy.STRUCTURE, blocks)] == [
        ("# A\n\n## B\n\nFirst.\n\nSecond.", "A > B"),
        ("## C\n\nThird.", "A > C"),
    ]


def test_structure_separates_repeated_heading_titles() -> None:
    blocks = [
        Block("## Q", section_path=("Q",), kind="heading"),
        Block("One.", section_path=("Q",)),
        Block("## Q", section_path=("Q",), kind="heading"),
        Block("Two.", section_path=("Q",)),
    ]
    contents = [chunk.content for chunk in split(ChunkStrategy.STRUCTURE, blocks)]
    assert contents == ["## Q\n\nOne.", "## Q\n\nTwo."]


def test_structure_keeps_code_whole_and_splits_only_oversized_blocks() -> None:
    code = "```\n" + "\n".join(f"x{n} = {n}" for n in range(4)) + "\n```"
    assert count_tokens(code) <= 32
    heading = Block("## Заголовок раздела с примером", section_path=("S",), kind="heading")
    blocks = [
        heading,
        Block(code, section_path=("S",), kind="pre"),
        Block(CYRILLIC * 5, section_path=("S",)),
        Block("Tail.", section_path=("S",)),
    ]
    chunks = split(ChunkStrategy.STRUCTURE, blocks)
    assert chunks[0].content == code
    assert len(chunks) > 3
    assert chunks[-1].content == "Tail."
    assert {chunk.section_title for chunk in chunks} == {"S"}
