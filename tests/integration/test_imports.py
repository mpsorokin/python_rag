from hashlib import sha256
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.modules.documents.uploads import IncomingFile
from app.rag.loaders.base import DocumentFormat
from tests.files import make_pdf
from tests.integration.helpers import create_workspace, sign_up, upload

pytestmark = pytest.mark.integration


async def test_csv_search_and_ocr_queue(client: AsyncClient, app: FastAPI) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    doc = await upload(client, path, "Code,Note\nA12,Port\nB42,Gate", "codes.csv")
    chunks = (await client.get(f"/documents/{doc}/chunks")).json()["items"]
    assert [c["content"] for c in chunks] == ["Code: A12\nNote: Port", "Code: B42\nNote: Gate"]
    response = await client.post(
        f"{path}/retrieve",
        json={"query": "B42", "options": {"search_mode": "keyword", "multi_query_enabled": True}},
    )
    assert response.json()["additional_queries"] == ["b42"]
    assert response.json()["items"][0]["section_title"] == "Row 3"
    dispatch = AsyncMock()
    app.state.dispatch_ocr = dispatch
    response = await client.post(
        f"{path}/documents?ocr=true", files={"file": ("scan.pdf", make_pdf([[]]))}
    )
    assert response.status_code == 202
    assert response.json()["format"] == "pdf_ocr"
    dispatch.assert_awaited_once()
    assert (await client.post(f"/documents/{response.json()['id']}/reindex")).status_code == 202
    assert dispatch.await_count == 2


async def test_import_authorizes_before_connect_and_indexes_snapshot(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    path = await create_workspace(client, owner)
    outsider = await sign_up(client, "outside@example.com")
    page = b"<html><body>Isolated guide</body></html>"
    snapshot = IncomingFile(
        "guide.html", DocumentFormat.HTML, len(page), sha256(page).hexdigest(), BytesIO(page)
    )
    download = AsyncMock(return_value=snapshot)
    monkeypatch.setattr("app.modules.documents.router.download", download)
    url = f"{path}/documents/import"
    body = {"url": "https://example.org/guide"}
    assert (await client.post(url, json=body, headers=outsider.headers)).status_code == 404
    download.assert_not_called()
    result = await client.post(url, json=body, headers=owner.headers)
    assert result.status_code == 202
    doc = result.json()["id"]
    assert (
        await client.post(f"/documents/{doc}/reindex", headers=owner.headers)
    ).status_code == 202
    chunks = await client.get(f"/documents/{doc}/chunks", headers=owner.headers)
    assert chunks.json()["items"][0]["content"] == "Isolated guide"
    assert (await client.get(f"/documents/{doc}/image", headers=owner.headers)).status_code == 404
    download.assert_awaited_once()
