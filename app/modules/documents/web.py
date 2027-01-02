"""Fetch one public page. Resolve and check at connection time, including redirects."""

import asyncio
import hashlib
import socket
from io import BytesIO
from ipaddress import IPv6Address, ip_address, ip_network

import aiohttp
from aiohappyeyeballs import AddrInfoType
from aiohttp.abc import ResolveResult
from aiohttp.resolver import ThreadedResolver
from pydantic import BaseModel, ConfigDict, Field
from yarl import URL

from app.modules.documents.errors import FileTooLargeError, InvalidUploadError
from app.modules.documents.uploads import MAX_FILE_BYTES, IncomingFile, detect_format

_TYPES = {"text/html": ".html", "text/plain": ".txt", "text/markdown": ".md", "text/csv": ".csv"}
_REDIRECTS = {301, 302, 303, 307, 308}


class WebImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)


def check_address(raw: str) -> None:
    address = ip_address(raw)
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            address = address.ipv4_mapped
        elif (
            address.scope_id
            or address.sixtofour
            or address.teredo
            or address not in ip_network("2000::/3")
        ):
            raise ValueError
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise ValueError


class PublicResolver(ThreadedResolver):
    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        records = await super().resolve(host, port, family)
        for record in records:
            check_address(record["host"])
        return records


def public_socket(info: AddrInfoType) -> socket.socket:
    # Literals can skip DNS. Check the exact numeric target handed to connect().
    family, kind, proto, _, address = info
    check_address(address[0])
    return socket.socket(family, kind, proto)


async def _fetch(client: aiohttp.ClientSession, url: URL) -> IncomingFile:
    for _ in range(6):
        if (
            url.scheme not in ("http", "https")
            or url.port != (443 if url.scheme == "https" else 80)
            or not url.raw_host
            or "%" in url.raw_host
            or url.raw_user is not None
            or url.raw_password is not None
            or len(str(url)) > 2048
        ):
            raise ValueError
        async with client.get(url, allow_redirects=False) as response:
            if response.status in _REDIRECTS:
                target = url.join(URL(response.headers.get("Location", "")))
                if target == url or (url.scheme == "https" and target.scheme != "https"):
                    raise ValueError
                url = target
                continue
            suffix = _TYPES.get(response.content_type)
            if (
                response.status != 200
                or not suffix
                or response.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise ValueError
            if (response.content_length or 0) > MAX_FILE_BYTES:
                raise FileTooLargeError
            data = BytesIO()
            digest = hashlib.sha256()
            async for chunk in response.content.iter_chunked(65536):
                if data.tell() + len(chunk) > MAX_FILE_BYTES:
                    raise FileTooLargeError
                data.write(chunk)
                digest.update(chunk)
            size = data.tell()
            if not size:
                raise ValueError
            # Keep credentials, paths and query parameters out of filenames and citations.
            filename = (url.raw_host or "page")[:200] + "-" + digest.hexdigest()[:10] + suffix
            data.seek(0)
            fmt = detect_format(data, filename)
            data.seek(0)
            return IncomingFile(filename, fmt, size, digest.hexdigest(), data)
    raise ValueError


async def download(source: WebImport) -> IncomingFile:
    try:
        async with (
            asyncio.timeout(15),
            aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(
                    resolver=PublicResolver(),
                    socket_factory=public_socket,
                    force_close=True,
                    use_dns_cache=False,
                ),
                auto_decompress=False,
                trust_env=False,
                cookie_jar=aiohttp.DummyCookieJar(),
                headers={"Accept-Encoding": "identity"},
            ) as client,
        ):
            return await _fetch(client, URL(source.url))
    except (aiohttp.ClientError, OSError, ValueError, UnicodeError) as exc:
        raise InvalidUploadError("Could not import a public text page") from exc
