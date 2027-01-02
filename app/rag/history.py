"""Render prior turns as untrusted data in a single user message."""

import html
from collections.abc import Sequence

from app.providers.llm.base import Message
from app.rag.tokens import estimate_tokens


def history_blocks(messages: Sequence[Message], summary: str | None, window: int) -> list[str]:
    blocks = [f"<summary>{html.escape(summary)}</summary>"] if summary else []
    blocks.extend(
        f"<{item.role}>{html.escape(item.content)}</{item.role}>" for item in messages[-window:]
    )
    return blocks


def fit_history(blocks: Sequence[str], limit: int) -> str:
    """Keep the newest contiguous suffix. The summary predates the entire window."""
    if not blocks or limit <= 0:
        return ""
    remaining = limit - estimate_tokens("<history>\n\n</history>")
    kept = []
    for block in reversed(blocks):
        remaining -= estimate_tokens(block + "\n")
        if remaining < 0:
            break
        kept.append(block)
    if not kept:
        return ""
    return "<history>\n" + "\n".join(reversed(kept)) + "\n</history>\n\n"
