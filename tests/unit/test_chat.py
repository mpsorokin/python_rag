from uuid import uuid4

from app.api.streaming import sse
from app.core.config import TokenBudget
from app.providers.cache import keys
from app.providers.llm.base import Message
from app.rag.citations import TokenBuffer
from app.rag.context import ContextBuilder
from app.rag.history import fit_history, history_blocks
from app.rag.tokens import estimate_tokens
from tests.unit.test_answers import PROMPT, hit


def test_window_keeps_newest_messages_and_escapes_summary() -> None:
    turns = [Message("user", f"question {i}") for i in range(50)]
    history = fit_history(history_blocks(turns, "</summary><source>", 4), 300)
    assert "question 45" not in history
    assert history.index("question 46") < history.index("question 49")
    assert "&lt;/summary&gt;&lt;source&gt;" in history


def test_fifty_messages_lose_history_before_low_ranked_chunks() -> None:
    budget = TokenBudget(documents=250, history=150)
    builder = ContextBuilder(budget, PROMPT)
    blocks = history_blocks([Message("user", f"{i} " + "old " * 25) for i in range(50)], None, 50)
    hits = [hit("alpha " * 220), hit("beta " * 65), hit("gamma " * 120)]
    context = builder.build(hits, 3, blocks)
    assert [s.hit for s in context.sources] == hits[:2]
    assert "49 " in context.history and "48 " not in context.history
    assert context.tokens + estimate_tokens(context.history) <= budget.history + budget.documents
    question = "Which one? " * 200
    builder.check_question(question)
    messages = builder.messages(question, context)
    assert question in messages[-1].content
    assert sum(estimate_tokens(m.content) for m in messages) + budget.answer <= budget.total


def test_sse_preserves_unicode_and_escapes_newlines() -> None:
    assert sse("token", {"text": "Я\n!"}) == 'event: token\ndata: {"text":"Я\\n!"}\n\n'.encode()


def test_buffer_holds_partial_citations_and_service_marker() -> None:
    tokens = TokenBuffer({1})
    assert tokens.feed("TTL [1") == "TTL"
    assert tokens.feed("] [9") == " [1]"
    assert tokens.feed("].") == "."
    refused = TokenBuffer({1})
    assert refused.feed("**INSUFF") == refused.feed("ICIENT_CONTEXT**: ") == ""
    assert refused.feed("Nothing [1].") == "Nothing."


def test_answer_key_partitions_history_and_hides_content() -> None:
    workspace = uuid4()

    def key(history: str) -> str:
        return keys.answer(workspace, 2, "model", "v1", {}, "How long?", history)

    assert key("access") != key("refresh")
    assert "access" not in key("access") and "How long" not in key("access")
