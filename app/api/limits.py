"""Request limits as route dependencies.

Limits of a workspace are checked after membership. Otherwise an outsider could use them up.
"""

from collections.abc import AsyncIterator
from hashlib import sha256
from ipaddress import IPv6Address, ip_address, ip_network
from uuid import UUID

from fastapi import Depends, Request

from app.core.config import ApiSettings
from app.modules.auth.dependencies import CurrentUser
from app.modules.workspaces.dependencies import ViewerContext
from app.providers.limits import RequestLimiter, Rule


def client_ip(request: Request) -> str:
    """Uvicorn applies X-Forwarded-For only to peers listed in FORWARDED_ALLOW_IPS."""
    host = request.client.host if request.client else "unknown"
    try:
        address = ip_address(host)
    except ValueError:
        return host
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One customer usually controls a whole /64 network.
        return str(ip_network((address, 64), strict=False))
    return host


def _state(request: Request) -> tuple[RequestLimiter, ApiSettings]:
    return request.app.state.limiter, request.app.state.settings


async def limit_ip(request: Request) -> None:
    limiter, settings = _state(request)
    await limiter.check(Rule("ip", client_ip(request), settings.rate_limit.ip))


async def limit_auth(request: Request) -> None:
    limiter, settings = _state(request)
    await limiter.check(Rule("auth_ip", client_ip(request), settings.rate_limit.auth_ip))


async def limit_login(request: Request, email: str) -> None:
    """Slow down guessing one password from many addresses."""
    limiter, settings = _state(request)
    digest = sha256(email.encode()).hexdigest()
    await limiter.check(Rule("login_email", digest, settings.rate_limit.login_email))


async def limit_mail(request: Request, user_id: UUID) -> None:
    limiter, settings = _state(request)
    await limiter.check(Rule("mail_user", user_id, settings.rate_limit.mail_user))


async def limit_search(request: Request, user: CurrentUser) -> None:
    limiter, settings = _state(request)
    await limiter.check(Rule("search_user", user.id, settings.rate_limit.search_user))


async def ask_slot(request: Request, user_id: UUID, workspace_id: UUID) -> AsyncIterator[None]:
    """Hold one of the workspace's slots until the whole answer has been sent."""
    limiter, settings = _state(request)
    await limiter.check(
        Rule("ask_user", user_id, settings.rate_limit.ask_user),
        Rule("ask_workspace", workspace_id, settings.rate_limit.ask_workspace),
    )
    async with limiter.slot("ask", workspace_id, settings.max_concurrent_asks):
        yield


async def _limit_ask(
    request: Request, user: CurrentUser, ctx: ViewerContext
) -> AsyncIterator[None]:
    async for _ in ask_slot(request, user.id, ctx.workspace_id):
        yield


IpLimit = Depends(limit_ip)
AuthLimit = Depends(limit_auth)
SearchLimit = Depends(limit_search)
AskLimit = Depends(_limit_ask)
