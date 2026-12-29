# KOSTNAD.md – varför allt är gratis

Projektet får inte kosta pengar. Varje externt beroende som läggs till listas här, i samma pull request, med skälet till att det är gratis och vilka villkor som gäller.

**Förutsättning:** projektet är privat och för personligt bruk. Om det någon gång ska användas i en organisation måste villkoren nedan ses över, särskilt för Docker Desktop, Tiingo och Yahoo.

## Grundregler

- Ingen betalmetod registreras hos någon tjänst (Tiingo, GitHub eller annan). Utan registrerat kort finns inget att debitera.
- Allt körs lokalt. Inga molntjänster, inga hanterade databaser och inga betal-API:er.
- Utgående trafik får bara gå till godkända adresser (se nedan). Det kontrolleras i koden av `SafeHttpClient`, både per källa och i transportlagret.
- Varje datakälla har en budgetvakt som stoppar vid 80 % av gratisgränsen, räknat i rullande fönster och sparat på disk. Gränserna finns i [`config/sources.toml`](config/sources.toml). Se [docs/datakallor.md](docs/datakallor.md).
- CI fäller bygget om ett beroende har en licens som inte är godkänd, eller om ett känt betalpaket dyker upp.

## Datakällor

| Källa | Användning | Gratis för att | Gränser | Villkor att känna till |
|---|---|---|---|---|
| Tiingo | Huvudkälla, dagspriser | Gratiskonto utan kort | 50 anrop/timme, 1 000/dygn | Gratisnivån gäller icke-kommersiellt bruk |
| yfinance (Yahoo) | Kontroll av priser | Inget konto | Odokumenterade, vi håller oss lågt | Yahoos villkor gäller personligt bruk |
| SEC EDGAR | Fundamenta, SIC-koder (senare) | Offentlig data, ingen nyckel | Ange User-Agent, max 10 anrop/s | Inga |
| FRED | Makrodata (senare) | Gratis nyckel | Generösa | Inga för personligt bruk |

## Godkända adresser för utgående trafik

Samma lista som i `config/sources.toml`. Ett test säkerställer att de stämmer överens.

- `api.tiingo.com`
- `query1.finance.yahoo.com`, `query2.finance.yahoo.com`, `fc.yahoo.com`
- `data.sec.gov`, `www.sec.gov`
- `api.stlouisfed.org`

## Infrastruktur och verktyg

| Verktyg | Licens / villkor | Kommentar |
|---|---|---|
| Docker Desktop | Gratis för personligt bruk | Kräver betald licens i organisationer med fler än 250 anställda eller mer än 10 miljoner dollar i omsättning |
| GitHub Actions | Gratis för publika repon | Repot är publikt |
| PostgreSQL (`postgres:17-alpine`) | PostgreSQL License | Image från Docker Hub |
| `python:3.13-slim`, `node:22-alpine`, `nginx:1.29-alpine` | PSF / MIT / BSD-2-Clause | Officiella images på Docker Hub. Anonym hämtning har en gräns per sex timmar, men det kostar inget. |
| `ghcr.io/astral-sh/uv` | MIT / Apache-2.0 | Används bara vid bygget av backend-imagen |

## Licenskontroll

`make licenses` (ingår i `make check` och CI) läser licensen för **alla** beroenden, även indirekta, och jämför dem mot [`config/licenses.toml`](config/licenses.toml). Policyfilen är den som gäller. Listorna nedan är en sammanfattning.

- **Okända licenser nekas.** En licens som inte kan tolkas till en tillåten SPDX-identifierare stoppar bygget tills någon har tagit ställning.
- **SPDX-uttryck tolkas:** `A OR B` räcker om ett av leden är tillåtet, `A AND B` kräver båda.
- **Overrides** för paket med bristfällig metadata måste ha en skriftlig motivering, annars läses policyn inte in.
- **Verifierat** med avsiktliga överträdelser: `pylint` (GPL-2.0) och `astroid` (LGPL-2.1), samt `ag-grid-enterprise` och `ag-charts-enterprise` (Commercial). Alla stoppades.

### Godkända licenser

MIT, MIT-0, BSD-2-Clause, BSD-3-Clause, ISC, 0BSD, Apache-2.0, PSF-2.0, Python-2.0, MPL-2.0, LGPL-3.0 (bara som biblioteksberoende), PostgreSQL, Unlicense, CC0-1.0, BlueOak-1.0.0, Zlib (lades till i #9: ingår i numpys sammansatta licens).

### Svartlistade paket (betalversioner)

| Paket | Varför | Använd i stället |
|---|---|---|
| `ag-grid-enterprise`, `@ag-grid-enterprise/*` | Kommersiell licens | `ag-grid-community` |
| `ag-charts-enterprise`, `@ag-charts-enterprise/*` | Kommersiell licens | `lightweight-charts` |
| `highcharts`, `highcharts-*` | Kommersiell licens | `lightweight-charts` |
| `vectorbtpro` | Betald prenumeration | Egen vektoriserad motor |
| `dockview-enterprise` | Separat kommersiell licens | `dockview-react` (MIT) |
| TradingView Charting Library | Separat licens | `lightweight-charts` (Apache-2.0, kräver en länk till TradingView) |

## Beroendelogg

Direkta beroenden. Indirekta beroenden kontrolleras automatiskt av `make licenses`.

### Backend (Python)

| Paket | Licens | Används till | Tillagt i |
|---|---|---|---|
| fastapi | MIT | HTTP-API | #1 |
| uvicorn | BSD-3-Clause | ASGI-server | #1 |
| pydantic | MIT | Datamodeller och validering | #1 |
| pydantic-settings | MIT | Konfiguration från `.env` | #1 |
| pytest, pytest-cov | MIT | Tester och täckning (utveckling) | #1 |
| httpx2 | BSD-3-Clause | HTTP-klient mot datakällor (`SafeHttpClient`), och testklient för API:et | #1, #7 |
| ruff | MIT | Kodstil och linting (utveckling) | #1 |
| mypy | MIT | Typkontroll (utveckling) | #1 |
| pre-commit | MIT | Kontroller före commit (utveckling) | #1 |
| detect-secrets | Apache-2.0 (saknas i paketets metadata, override i `config/licenses.toml`) | Hindrar att hemligheter checkas in (utveckling) | #1 |
| pip-licenses | MIT | Läser licenser för licenskontrollen (utveckling) | #3 |
| duckdb | MIT | Frågemotor för datasjön | #10 |
| exchange_calendars | Apache-2.0 | NYSE-kalendern för kontroll av saknade handelsdagar | #11 |
| pyarrow | Apache-2.0 | Parquet-filer och Arrow-tabeller | #10 |
| sqlalchemy | MIT | Databaslager för körregistret | #41 |
| alembic | MIT | Migreringar av databasen (drar in mako, MIT, och markupsafe, BSD-3-Clause) | #41 |
| psycopg, psycopg-binary | LGPL-3.0-only (biblioteksberoende, oförändrat). Binärhjulet innehåller libpq (PostgreSQL License). | Drivrutin mot Postgres | #41 |
| nautilus_trader (valfritt, `--extra nautilus`) | LGPL-3.0-or-later (biblioteksberoende, oförändrat). Drar in fsspec och msgspec (BSD-3-Clause), portion (LGPL-3.0), sortedcontainers (Apache-2.0) och tqdm (MPL-2.0 och MIT), och låser uvloop till 0.22. | Andra motorn för jämförelse (#73). Körs helt lokalt, utan konto eller nätverk. Hjulet är cirka 190 MB och gör Docker-avbilden större. Finns för Linux och macOS 26 och senare, så det installeras i Docker och CI på Linux. | #73 |
| yfinance | Apache-2.0 | Kontrollkälla för priser (Yahoo). Drar in pandas, numpy, curl_cffi, peewee m.fl. Peewee har override (MIT enligt LICENSE-filen). | #9 |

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
| @testing-library/user-event | MIT | Klick och tangenter i komponenttester | #53 |
| dockview-react (och dockview, dockview-core) | MIT | Dockbara paneler i arbetsytan. Betalpaketet `dockview-enterprise` står i licenspolicyns förbudslista. | #55 |
| lightweight-charts (och fancy-canvas) | Apache-2.0 | Grafer. Licensen kräver attribution och en länk till TradingView: logotypen i varje graf länkar dit, och attributionen står i hjälppanelen (HELP). Inget laddas från nätet. | #57 |
| ag-grid-community, ag-grid-react | MIT | Bevakningslistan. Bara gratismodulerna registreras, och teman hämtar inga typsnitt från Google (`loadThemeGoogleFonts` av). `ag-grid-enterprise` står i förbudslistan. | #58 |
| monaco-editor, @monaco-editor/react (och @monaco-editor/loader, marked, dompurify) | MIT (dompurify: MPL-2.0 eller Apache-2.0) | Editorn i strategilabbet. Paketerad med appen: laddaren pekas mot det lokala paketet i stället för sitt standard-CDN (jsdelivr), och bara editorns kärna, Python och JSON laddas. | #60 |
| @playwright/test | Apache-2.0 | Röktest i webbläsare. Använder systemets Chrome (förinstallerad på GitHubs Linux-maskiner), så ingen webbläsare laddas ner. | #53 |
