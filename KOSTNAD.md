# KOSTNAD.md – varför allt är gratis

Projektet får inte kosta pengar. Varje externt beroende som läggs till listas här, i samma pull request, med skälet till att det är gratis och vilka villkor som gäller.

**Förutsättning:** projektet är privat och för personligt bruk. Om det någon gång ska användas i en organisation måste villkoren nedan ses över, särskilt för Docker Desktop, Tiingo och Yahoo.

## Grundregler

- Ingen betalmetod registreras hos någon tjänst (Tiingo, GitHub eller annan). Utan registrerat kort finns inget att debitera.
- Allt körs lokalt. Inga molntjänster, inga hanterade databaser och inga betal-API:er.
- Utgående trafik får bara gå till godkända adresser (se nedan). Det kontrolleras i koden.
- Varje datakälla har en budgetvakt som stoppar vid 80 % av gratisgränsen.
- CI fäller bygget om ett beroende har en licens som inte är godkänd, eller om ett känt betalpaket dyker upp.

## Datakällor

| Källa | Användning | Gratis för att | Gränser | Villkor att känna till |
|---|---|---|---|---|
| Tiingo | Huvudkälla, dagspriser | Gratiskonto utan kort | 50 anrop/timme, 1 000/dygn | Gratisnivån gäller icke-kommersiellt bruk |
| yfinance (Yahoo) | Kontroll av priser | Inget konto | Odokumenterade, vi håller oss lågt | Yahoos villkor gäller personligt bruk |
| SEC EDGAR | Fundamenta, SIC-koder (senare) | Offentlig data, ingen nyckel | Ange User-Agent, max 10 anrop/s | Inga |
| FRED | Makrodata (senare) | Gratis nyckel | Generösa | Inga för personligt bruk |

## Godkända adresser för utgående trafik

- `api.tiingo.com`
- `query1.finance.yahoo.com`, `query2.finance.yahoo.com`, `fc.yahoo.com`
- `data.sec.gov`, `www.sec.gov`
- `api.stlouisfed.org`

## Infrastruktur och verktyg

| Verktyg | Licens / villkor | Kommentar |
|---|---|---|
| Docker Desktop | Gratis för personligt bruk | Kräver betald licens i organisationer med fler än 250 anställda eller mer än 10 miljoner dollar i omsättning |
| GitHub Actions | Gratis för publika repon | Repot är publikt |
| PostgreSQL | PostgreSQL License | |

## Godkända licenser för beroenden

MIT, BSD-2-Clause, BSD-3-Clause, ISC, Apache-2.0, PSF-2.0, LGPL-3.0 (bara som biblioteksberoende), MPL-2.0, PostgreSQL, Python-2.0, 0BSD, Unlicense, CC0-1.0.

## Svartlistade paket (betalversioner)

| Paket | Varför | Använd i stället |
|---|---|---|
| `ag-grid-enterprise` | Kommersiell licens | `ag-grid-community` |
| `highcharts` | Kommersiell licens | `lightweight-charts` |
| `vectorbtpro` | Betald prenumeration | Egen vektoriserad motor |
| TradingView Charting Library | Separat licens | `lightweight-charts` (Apache-2.0, kräver en länk till TradingView) |

## Beroendelogg

Direkta beroenden. Indirekta beroenden kontrolleras automatiskt av licenskontrollen (issue #3).

### Backend (Python)

| Paket | Licens | Används till | Tillagt i |
|---|---|---|---|
| fastapi | MIT | HTTP-API | #1 |
| uvicorn | BSD-3-Clause | ASGI-server | #1 |
| pydantic | MIT | Datamodeller och validering | #1 |
| pydantic-settings | MIT | Konfiguration från `.env` | #1 |
| pytest, pytest-cov | MIT | Tester och täckning (utveckling) | #1 |
| httpx2 | BSD-3-Clause | Testklient för API:et (utveckling) | #1 |
| ruff | MIT | Kodstil och linting (utveckling) | #1 |
| mypy | MIT | Typkontroll (utveckling) | #1 |
| pre-commit | MIT | Kontroller före commit (utveckling) | #1 |
| detect-secrets | Apache-2.0 (saknas i paketets metadata, se projektets LICENSE) | Hindrar att hemligheter checkas in (utveckling) | #1 |

### Frontend (Node)

| Paket | Licens | Används till | Tillagt i |
|---|---|---|---|
| react, react-dom | MIT | Gränssnitt | #1 |
| vite, @vitejs/plugin-react | MIT | Bygg och utvecklingsserver | #1 |
| typescript | Apache-2.0 | Typer | #1 |
| oxlint | MIT | Linting | #1 |
| prettier | MIT | Kodstil | #1 |
| vitest, jsdom | MIT | Tester | #1 |
| @testing-library/react, @testing-library/jest-dom | MIT | Komponenttester | #1 |
