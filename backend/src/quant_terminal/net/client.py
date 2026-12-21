"""Säker HTTP-klient för externa datakällor.

Skyddslager för varje anrop:
1. **Källans allowlist.** URL:en måste vara https och värden måste tillhöra källan.
   Kontrolleras innan något annat händer.
2. **Budgetvakt.** Anropet registreras först, och nekas om budgeten är slut.
   Varje omförsök räknas som ett nytt anrop.
3. **Transportspärr.** Varje förfrågan som faktiskt skickas kontrolleras igen mot
   alla tillåtna värdar. Omdirigeringar följs aldrig automatiskt.
4. **Omförsök** vid 429, 5xx och nätverksfel, med exponentiell backoff och
   Retry-After, aldrig fler än budgeten tillåter.
5. **Loggning** av varje anrop, där nycklar och tokens alltid är maskerade.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx2 as httpx

from quant_terminal.net.budget import BudgetGuard
from quant_terminal.net.sources import SourceConfig, Sources

log = logging.getLogger("quant_terminal.net")

_SECRET_PARAM = re.compile(r"(token|key|secret|password|signature|auth)", re.IGNORECASE)
_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_BACKOFF_SECONDS = 60.0


class HostNotAllowedError(Exception):
    """Anropet gick till en värd eller ett protokoll som inte är tillåtet."""


class RetriesExhaustedError(Exception):
    """Alla omförsök misslyckades."""


def redact_url(url: str | httpx.URL) -> str:
    """Maskerar värden för parametrar som kan vara hemliga (token, api_key ...)."""
    parts = urlsplit(str(url))
    query = [
        (k, "***" if _SECRET_PARAM.search(k) else v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(query, safe="*")))


class AllowlistTransport(httpx.BaseTransport):
    """Släpper bara igenom https-förfrågningar till tillåtna värdar."""

    def __init__(self, allowed_hosts: frozenset[str], inner: httpx.BaseTransport) -> None:
        self._allowed = allowed_hosts
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.url.scheme != "https" or host not in self._allowed:
            msg = f"transportspärr: {redact_url(request.url)} är inte en tillåten https-värd"
            raise HostNotAllowedError(msg)
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


class SafeHttpClient:
    """HTTP-klient med allowlist, budgetvakt, strypning och omförsök."""

    def __init__(
        self,
        sources: Sources,
        budget: BudgetGuard,
        *,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        user_agent: str = "quant-terminal",
    ) -> None:
        self._sources = sources
        self._budget = budget
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request: dict[str, float] = {}
        self._client = httpx.Client(
            transport=AllowlistTransport(sources.all_hosts, transport or httpx.HTTPTransport()),
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": user_agent},
        )

    def __enter__(self) -> SafeHttpClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Stänger anslutningarna."""
        self._client.close()

    def _check_url(self, source: SourceConfig, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https":
            msg = f"{source.name}: bara https är tillåtet, fick {redact_url(url)}"
            raise HostNotAllowedError(msg)
        if parts.hostname not in source.hosts:
            msg = (
                f"{source.name}: värden {parts.hostname!r} är inte tillåten. "
                f"Tillåtna: {', '.join(source.hosts)} (se config/sources.toml och KOSTNAD.md)"
            )
            raise HostNotAllowedError(msg)

    def _throttle(self, source: SourceConfig) -> None:
        last = self._last_request.get(source.name)
        if last is not None and source.min_interval_seconds > 0:
            wait = source.min_interval_seconds - (self._monotonic() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_request[source.name] = self._monotonic()

    def _backoff(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None and (retry_after := response.headers.get("Retry-After")):
            try:
                return min(float(retry_after), MAX_BACKOFF_SECONDS)
            except ValueError:
                pass
        return min(self._backoff_base * 2**attempt, MAX_BACKOFF_SECONDS)

    def get(
        self,
        source_name: str,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        """GET mot en källa. Returnerar svaret för status som inte ska försökas om.

        Ger `HostNotAllowedError`, `BudgetExceededError` eller `RetriesExhaustedError`.
        Svar med 4xx (utom 429) returneras, och anroparen avgör vad som är fel.
        """
        source = self._sources.get(source_name)
        self._check_url(source, url)

        last_problem = ""
        for attempt in range(self._max_retries + 1):
            self._budget.reserve(source)
            self._throttle(source)
            started = time.perf_counter()
            response: httpx.Response | None = None
            try:
                response = self._client.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:
                last_problem = f"nätverksfel ({type(exc).__name__})"
                log.warning(
                    "%s GET %s -> %s, försök %d",
                    source.name,
                    redact_url(url),
                    last_problem,
                    attempt + 1,
                )
            else:
                elapsed_ms = (time.perf_counter() - started) * 1000
                log.info(
                    "%s GET %s -> %d (%.0f ms, försök %d)",
                    source.name,
                    redact_url(response.request.url),
                    response.status_code,
                    elapsed_ms,
                    attempt + 1,
                )
                if response.status_code not in _RETRY_STATUS:
                    return response
                last_problem = f"HTTP {response.status_code}"

            if attempt < self._max_retries:
                self._sleep(self._backoff(attempt, response))

        msg = (
            f"{source.name}: {redact_url(url)} misslyckades efter "
            f"{self._max_retries + 1} försök (senast {last_problem})"
        )
        raise RetriesExhaustedError(msg)
