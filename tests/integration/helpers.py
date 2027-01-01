from dataclasses import dataclass

from httpx import AsyncClient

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
