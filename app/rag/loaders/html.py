import re

from bs4 import BeautifulSoup, Tag
from bs4.element import CData, NavigableString

from app.rag.loaders.base import Block, SectionTracker

_HIDDEN = ["head", "script", "style", "noscript", "template", "svg", "nav"]
_HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
_BLOCKS = [
    *_HEADINGS, "address", "article", "aside", "blockquote", "body", "caption", "dd", "details",
    "div", "dl", "dt", "figcaption", "figure", "footer", "form", "header", "html", "li", "main",
    "ol", "p", "pre", "section", "summary", "table", "td", "th", "tr", "ul",
]  # fmt: skip


def load_html(data: bytes) -> list[Block]:
    # Beautiful Soup also honours the encoding declared in <meta>.
    soup = BeautifulSoup(data, "html.parser")
    for element in soup.find_all(_HIDDEN):
        element.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for table in soup.find_all("table"):
        # Tables with nested blocks are page layout rather than data.
        if table.find(["table", "pre", *_HEADINGS]) is None:
            _flatten_table(soup, table)

    blocks: list[Block] = []
    sections = SectionTracker()
    for parent, text in _text_runs(soup):
        if not text.strip():
            continue
        name = parent.name if parent else ""
        if name in _HEADINGS:
            sections.enter(int(name[1]), text)
            blocks.append(Block(text, section_path=sections.path, kind="heading"))
        elif name == "pre":
            blocks.append(Block(text, section_path=sections.path, kind="pre"))
        else:
            blocks.append(Block(text, section_path=sections.path))
    return blocks


def _flatten_table(soup: BeautifulSoup, table: Tag) -> None:
    rows = (
        " | ".join(" ".join(cell.get_text(" ").split()) for cell in row.find_all(["td", "th"]))
        for row in table.find_all("tr")
    )
    flat = soup.new_tag("pre")
    flat.string = "\n".join(rows)
    table.replace_with(flat)


def _text_runs(soup: BeautifulSoup) -> list[tuple[Tag | None, str]]:
    """Group strings by their nearest block element. Iterative: nesting depth is untrusted."""
    runs: list[tuple[Tag | None, list[str]]] = []
    for node in soup.descendants:
        # Exact types exclude comments and doctypes, which subclass NavigableString.
        if type(node) not in (NavigableString, CData):
            continue
        parent = node.find_parent(_BLOCKS)
        text = str(node)
        if parent is None or parent.name != "pre":
            text = re.sub(r"[^\S\n]*\n[^\S\n]*", "\n", text)
        if runs and runs[-1][0] is parent:
            runs[-1][1].append(text)
        else:
            runs.append((parent, [text]))
    return [(parent, "".join(parts)) for parent, parts in runs]
