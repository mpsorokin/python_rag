from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp.resolver import ThreadedResolver
from yarl import URL

from app.modules.documents import web
from app.modules.documents.errors import FileTooLargeError, InvalidUploadError
from app.rag.errors import IngestionError
from app.rag.loaders.csv_rows import load_csv


def test_csv_records_are_atomic_and_quoted() -> None:
    blocks = load_csv(b'code;note\r\n123;"one;two\nthree"\r\n456;four')
    assert [b.text for b in blocks] == ["code: 123\nnote: one;two\nthree", "code: 456\nnote: four"]
    for data in (b"a,b\n1", b"a,a\n1,2", b'a,b\n1,"2'):
        with pytest.raises(IngestionError):
            load_csv(data)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "192.168.3.4",
        "169.254.169.254",
        "0.0.0.0",  # noqa: S104 - rejected as a connection target
        "224.1.1.1",
        "100.64.1.1",
        "::1",
        "fd00::1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
    ],
)
def test_forbid_internal_addresses(address: str) -> None:
    with pytest.raises(ValueError):
        web.check_address(address)


async def test_mixed_dns_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    records = [{"host": "1.1.1.1"}, {"host": "10.0.0.1"}]
    monkeypatch.setattr(ThreadedResolver, "resolve", AsyncMock(return_value=records))
    with pytest.raises(ValueError):
        await web.PublicResolver().resolve("example.org")


@pytest.mark.parametrize(
    "url",
    [
        "file:///test",
        "http://localhost:9000",
        "http://user:pass@example.org",
        "http://127.0.0.1/",
        "http://[::1]/",
    ],
)
async def test_blocked_url(url: str) -> None:
    with pytest.raises(InvalidUploadError):
        await web.download(web.WebImport(url=url))


async def test_redirect_policy_and_stream_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MagicMock()
    response = MagicMock()
    client.get.return_value.__aenter__.return_value = response
    response.status = 302
    response.headers = {"Location": "https://example.org:8443/bad"}
    with pytest.raises(ValueError):
        await web._fetch(client, URL("https://example.org/"))
    assert client.get.call_count == 1
    response.status, response.headers = 200, {}
    response.content_type, response.content_length = "text/html", None
    response.content.iter_chunked.return_value.__aiter__.return_value = [b"<p>", b"one</p>"]
    result = await web._fetch(client, URL("https://example.org/?private"))
    assert result.file.read() == b"<p>one</p>"
    assert "private" not in result.filename
    monkeypatch.setattr(web, "MAX_FILE_BYTES", 5)
    with pytest.raises(FileTooLargeError):
        await web._fetch(client, URL("https://example.org/"))
