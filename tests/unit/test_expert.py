from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from app.rag.strategy import adaptive_k
from scripts import mcp_server


def test_adaptive_limits() -> None:
    assert adaptive_k("сравни планы", 20, 5) == 20
    assert adaptive_k("два слова", 20, 5) == 10
    assert adaptive_k("ORB-4290", 20, 5) == 5


async def test_mcp_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    call = AsyncMock(return_value={"items": []})
    monkeypatch.setattr(mcp_server, "_call", call)
    async with create_connected_server_and_client_session(mcp_server.server) as session:
        tools = await session.list_tools()
        assert {tool.name for tool in tools.tools} == {"search", "ask"}
        response = await session.call_tool("search", {"query": "guide"})
        assert not response.isError
        call.assert_awaited_once_with("search", {"query": "guide", "top_k": 5})


async def test_mcp_will_not_send_tokens_over_cleartext(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGEHUB_API", "http://example.org")
    monkeypatch.setenv("KNOWLEDGEHUB_WORKSPACE", str(uuid4()))
    with pytest.raises(ValueError):
        await mcp_server.ask("question")
