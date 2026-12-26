"""Skydd för det lokala API:t mot anrop från andra webbsidor.

Terminalen nås bara från den egna datorn, men en vanlig webbsida i samma webbläsare kan
ändå skicka anrop till `localhost`. Det här mellanlagret stänger de vägarna:

- **Host:** bara kända värdnamn godkänns. Det stoppar DNS-rebinding, där en främmande
  domän pekas om till 127.0.0.1 så att webbläsaren tror att anropet är samma ursprung.
- **Origin och Sec-Fetch-Site:** anrop som ändrar något (POST, PUT, PATCH, DELETE) och
  alla WebSocket-anslutningar måste komma från samma ursprung som terminalen. WebSocket
  omfattas inte av webbläsarens CORS-skydd och måste därför kontrolleras här.
- **Content-Type:** ändrande anrop måste skicka JSON. Formulär och text, som andra sidor
  kan skicka utan förhandsfråga till servern, nekas.

Anrop utan Origin (curl, kommandoraden, tester) godkänns, eftersom webbläsare alltid
skickar Origin för ändrande anrop och WebSocket.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterable, MutableMapping
from typing import Any
from urllib.parse import urlsplit

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
JSON_TYPES = ("application/json",)


def _hostname(host: str) -> str:
    """Värdnamnet utan port, i gemener. Hanterar IPv6 som [::1]:8080."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


class LocalOnlyMiddleware:
    """ASGI-mellanlager som släpper igenom anrop från den egna terminalen."""

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str]) -> None:
        self.app = app
        self.allowed_hosts = frozenset(h.lower() for h in allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        problem = self.check(scope)
        if problem is None:
            await self.app(scope, receive, send)
            return
        status, detail = problem
        if scope["type"] == "websocket":
            # Stäng innan anslutningen accepteras (policy violation).
            await receive()
            await send({"type": "websocket.close", "code": 1008, "reason": detail[:120]})
            return
        body = json.dumps({"detail": detail}, ensure_ascii=False).encode()
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    def check(self, scope: Scope) -> tuple[int, str] | None:
        """None om anropet är godkänt, annars (status, förklaring)."""
        headers = _headers(scope)
        host = headers.get("host", "")
        if _hostname(host) not in self.allowed_hosts:
            return 403, f"otillåten Host: {host or '(saknas)'}"
        is_ws = scope["type"] == "websocket"
        if not is_ws and scope.get("method", "GET").upper() not in UNSAFE_METHODS:
            return None
        return _check_origin(headers, host) or (None if is_ws else _check_json(headers))


def _check_origin(headers: dict[str, str], host: str) -> tuple[int, str] | None:
    """Ändrande anrop och WebSocket måste komma från samma ursprung som terminalen."""
    if headers.get("sec-fetch-site", "") == "cross-site":
        return 403, "anrop från en annan webbplats är inte tillåtna"
    origin = headers.get("origin")
    if origin is None:
        return None  # inte en webbläsare: curl, kommandoraden, tester
    if origin == "null":
        return 403, "anrop utan ursprung (Origin: null) är inte tillåtna"
    parts = urlsplit(origin)
    if parts.netloc.lower() != host.lower() or parts.scheme not in ("http", "https"):
        return 403, f"anrop från {origin} är inte tillåtna, bara från terminalen själv"
    return None


def _check_json(headers: dict[str, str]) -> tuple[int, str] | None:
    """Ändrande anrop måste skicka JSON, som andra sidor inte kan skicka utan förhandsfråga."""
    ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if ctype not in JSON_TYPES:
        return 415, "ändrande anrop måste skicka JSON (Content-Type: application/json)"
    return None
