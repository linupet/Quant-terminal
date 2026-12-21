"""Tiingo-adapter för dagspriser (End-of-Day).

- En förfrågan per ticker hämtar hela den efterfrågade perioden. Tiingo räknar det
  som ett anrop oavsett längd.
- API-nyckeln skickas i headern `Authorization: Token <nyckel>`, aldrig i URL:en.
- Råpriser, `divCash` och `splitFactor` sparas. Tiingos justerade stängningskurs
  sparas bara som kontroll (`vendor_adj_close`).
- Inkrementellt: anroparen anger `start` (dagen efter senast sparade dag). Råpriser
  ändras inte retroaktivt vid split, så det är säkert (ADR-0003).
- En okänd eller avnoterad ticker ger `NOT_FOUND`, och ett trasigt svar ger `INVALID`.
  Inget av dem stoppar hämtningen av övriga tickers. Slut på budget stoppar allt.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from quant_terminal.data.models import (
    AdapterInfo,
    DailyBar,
    FetchResult,
    FetchStatus,
    FetchSummary,
)
from quant_terminal.net import BudgetExceededError, RetriesExhaustedError, SafeHttpClient

log = logging.getLogger("quant_terminal.data.tiingo")

BASE_URL = "https://api.tiingo.com/tiingo/daily"
_AUTH_FAILED = frozenset({401, 403})
_HTTP_CLIENT_ERROR = 400

INFO = AdapterInfo(
    name="tiingo",
    source="tiingo",
    cost="gratis (konto utan kort)",
    terms="Tiingos gratisnivå gäller icke-kommersiellt bruk, se KOSTNAD.md",
    limits="50 anrop/timme, 1 000/dygn. Budgetvakten stoppar vid 40 respektive 800.",
)


class MissingApiKeyError(Exception):
    """TIINGO_API_KEY saknas."""


class _Row(BaseModel):
    """En prisrad som Tiingo levererar den. Okända extrafält ignoreras."""

    model_config = ConfigDict(extra="ignore")

    date: datetime
    open: float = Field(ge=0)
    high: float = Field(ge=0)
    low: float = Field(ge=0)
    close: float = Field(ge=0)
    volume: float = Field(ge=0)
    adjClose: float | None = None  # noqa: N815 (Tiingos fältnamn)
    divCash: float = Field(default=0.0, ge=0)  # noqa: N815
    splitFactor: float = Field(default=1.0, gt=0)  # noqa: N815

    def to_bar(self) -> DailyBar:
        return DailyBar(
            day=self.date.date(),
            open=self.open,
            high=self.high,
            low=self.low,
            close=self.close,
            volume=self.volume,
            div_cash=self.divCash,
            split_factor=self.splitFactor,
            vendor_adj_close=self.adjClose,
        )


def tiingo_symbol(ticker: str) -> str:
    """Tiingo skriver aktieklasser med bindestreck och gemener: BRK.B blir brk-b."""
    return ticker.replace(".", "-").lower()


class TiingoAdapter:
    """Hämtar dagspriser från Tiingo via den säkra HTTP-klienten."""

    info = INFO

    def __init__(self, client: SafeHttpClient, api_key: SecretStr | None) -> None:
        if api_key is None or not api_key.get_secret_value().strip():
            msg = (
                "TIINGO_API_KEY saknas. Skapa ett gratiskonto utan kort på tiingo.com "
                "och lägg nyckeln i .env (TIINGO_API_KEY=...)."
            )
            raise MissingApiKeyError(msg)
        self._client = client
        self._headers: Mapping[str, str] = {
            "Authorization": f"Token {api_key.get_secret_value().strip()}",
            "Content-Type": "application/json",
        }

    def fetch_daily(
        self, ticker: str, start: date | None = None, end: date | None = None
    ) -> FetchResult:
        """Hämtar dagspriser för en ticker. `start` saknas betyder hela historiken."""
        if start and end and start > end:
            return FetchResult(ticker, FetchStatus.EMPTY, message="start efter slut")
        # Tiingo ger bara senaste dagen utan startDate, så hela historiken kräver ett tidigt datum.
        params = {
            "format": "json",
            "resampleFreq": "daily",
            "startDate": (start or date(1900, 1, 1)).isoformat(),
        }
        if end is not None:
            params["endDate"] = end.isoformat()

        url = f"{BASE_URL}/{tiingo_symbol(ticker)}/prices"
        response = self._client.get("tiingo", url, params=params, headers=self._headers)

        if response.status_code in _AUTH_FAILED:
            # Fel nyckel påverkar alla tickers: stoppa direkt i stället för att bränna budget.
            msg = (
                f"Tiingo nekade nyckeln (HTTP {response.status_code}). Kontrollera TIINGO_API_KEY."
            )
            raise PermissionError(msg)
        if response.status_code >= _HTTP_CLIENT_ERROR:
            message = f"HTTP {response.status_code}: {_detail(response.text)}"
            return FetchResult(ticker, FetchStatus.NOT_FOUND, message=message)
        try:
            payload = response.json()
        except ValueError:
            return FetchResult(ticker, FetchStatus.INVALID, message="svaret var inte JSON")
        return _parse_payload(ticker, payload)

    def fetch_many(
        self,
        tickers: Iterable[str],
        start_by_ticker: Mapping[str, date] | None = None,
        end: date | None = None,
    ) -> FetchSummary:
        """Hämtar flera tickers. Fel för enskilda tickers stoppar inte de övriga.

        Om budgeten tar slut avbryts hämtningen och resten lämnas till nästa körning.
        """
        summary = FetchSummary()
        start_by_ticker = start_by_ticker or {}
        tickers = list(tickers)
        for i, ticker in enumerate(tickers, start=1):
            try:
                result = self.fetch_daily(ticker, start_by_ticker.get(ticker), end)
            except BudgetExceededError as exc:
                summary.stopped_reason = str(exc)
                log.warning("Hämtningen avbröts: %s", exc)
                break
            except RetriesExhaustedError as exc:
                result = FetchResult(ticker, FetchStatus.INVALID, message=str(exc))
            summary.results.append(result)
            log.info(
                "tiingo %-6s %s (%d dagar) [%d/%d]",
                ticker,
                result.status,
                len(result.bars),
                i,
                len(tickers),
            )
        return summary


def _parse_payload(ticker: str, payload: object) -> FetchResult:
    """Tolkar Tiingos JSON: en lista med rader, eller ett objekt med felbeskrivning."""
    if isinstance(payload, dict):
        detail = str(payload.get("detail", payload))[:200]
        return FetchResult(ticker, FetchStatus.NOT_FOUND, message=detail)
    if not isinstance(payload, list):
        return FetchResult(ticker, FetchStatus.INVALID, message="oväntat JSON-format")
    if not payload:
        return FetchResult(ticker, FetchStatus.EMPTY, message="ingen data i perioden")
    try:
        bars = sorted((_Row.model_validate(row).to_bar() for row in payload), key=lambda b: b.day)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(p) for p in first["loc"])
        message = f"ogiltig rad ({loc}: {first['msg']})"
        return FetchResult(ticker, FetchStatus.INVALID, message=message)
    if len({b.day for b in bars}) != len(bars):
        message = "samma datum förekommer två gånger"
        return FetchResult(ticker, FetchStatus.INVALID, message=message)
    return FetchResult(ticker, FetchStatus.OK, tuple(bars))


def _detail(text: str) -> str:
    return " ".join(text.split())[:200] or "(tomt svar)"
