import re

from markdown_it import MarkdownIt

from app.rag.loaders.base import Block, BlockKind, SectionTracker
from app.rag.loaders.text import decode_text

# Without this, CommonMark reads YAML front matter as a heading.
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---(?:\n|\Z)", re.DOTALL)


def load_markdown(data: bytes) -> list[Block]:
    text = decode_text(data).replace("\r\n", "\n").replace("\r", "\n")
    blocks: list[Block] = []
    if front_matter := _FRONT_MATTER.match(text):
        blocks.append(Block(front_matter[1], kind="pre"))
        text = text[front_matter.end() :]

    lines = text.split("\n")
    sections = SectionTracker()
    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    for position, token in enumerate(tokens):
        # Top-level tokens carry source line ranges, so the original markup is preserved.
        if token.level != 0 or token.map is None:
            continue
        source = "\n".join(lines[token.map[0] : token.map[1]])
        if token.type == "heading_open":
            inline = tokens[position + 1].children or []
            title = "".join(
                child.content if child.type in ("text", "code_inline") else " "
                for child in inline
                if child.content or child.type in ("softbreak", "hardbreak")
            )
            sections.enter(int(token.tag[1:]), title)
            blocks.append(Block(source, section_path=sections.path, kind="heading"))
        else:
            kind: BlockKind = "text" if token.type == "paragraph_open" else "pre"
            blocks.append(Block(source, section_path=sections.path, kind=kind))
    return blocks
