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

Fylls på i takt med att beroenden läggs till.
