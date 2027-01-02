from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from decimal import Decimal

from httpx import AsyncClient

from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    Message,
    StopReason,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)

PASSWORD = "example-test-password"


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    access: str
    refresh: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access}"}


class SpyLLM(LLMProvider):
    """Remember everything sent to the model. Every call costs the same."""

    def __init__(
        self,
        reply: str = "Noted [1].",
        *,
        name: str = "spy",
        price: str = "0",
        bound: str | None = None,
    ) -> None:
        self.name = name
        self.sent: list[str] = []
        self._reply = reply
        self._price = Decimal(price)
        self._bound = Decimal(bound or price)

    def cost(self, usage: TokenUsage) -> Decimal:
        return self._price

    def max_cost(self, messages: Sequence[Message], options: GenerationOptions) -> Decimal:
        return self._bound

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        self.sent.append("\n".join(item.content for item in messages))
        yield TextDelta(self._reply)
        yield StreamEnd(TokenUsage(100, 10), self.name, StopReason.END, self._price)


async def sign_up(client: AsyncClient, email: str = "owner@example.com") -> Account:
    body = {"email": email, "password": PASSWORD}
    registration = await client.post("/auth/register", json=body)
    assert registration.status_code == 201, registration.text
    login = await client.post("/auth/login", json=body)
    assert login.status_code == 200, login.text
    tokens = login.json()
    return Account(
        registration.json()["id"], email, tokens["access_token"], tokens["refresh_token"]
    )


async def create_workspace(client: AsyncClient, owner: Account, name: str = "Docs") -> str:
    response = await client.post("/workspaces", headers=owner.headers, json={"name": name})
    assert response.status_code == 201, response.text
    return f"/workspaces/{response.json()['id']}"


async def invite(
    client: AsyncClient, path: str, owner: Account, member: Account, role: str
) -> None:
    response = await client.post(
        f"{path}/members", headers=owner.headers, json={"email": member.email, "role": role}
    )
    assert response.status_code == 201, response.text
    assert response.json() == {"user_id": member.id, "role": role, "email": member.email}


async def upload(client: AsyncClient, path: str, content: str, name: str = "doc.txt") -> str:
    response = await client.post(f"{path}/documents", files={"file": (name, content.encode())})
    assert response.status_code == 202
    doc_id: str = response.json()["id"]
    status = (await client.get(f"/documents/{doc_id}/status")).json()
    assert status["status"] == "ready", status
    return doc_id
