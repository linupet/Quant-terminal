# Quant Terminal

[![CI](https://github.com/linupet/Quant-terminal/actions/workflows/ci.yml/badge.svg)](https://github.com/linupet/Quant-terminal/actions/workflows/ci.yml)

En terminal för kvantitativ research och backtesting, med ett gränssnitt inspirerat av Bloomberg. Privat projekt som byggs med samma krav som om det skulle användas i en fond.

> **Status:** Fas 0 – grund. Se [milstolparna](https://github.com/linupet/Quant-terminal/milestones) för planen och [issues](https://github.com/linupet/Quant-terminal/issues) för pågående arbete.

## Omfattning i första versionen

- **Universum:** amerikanska halvledaraktier (beståndsdelar i SMH och SOXX) plus referenserna SMH, SOXX, SPY och QQQ.
- **Data:** daglig OHLCV. Tiingo är huvudkälla och yfinance används för att kontrollera den. Allt är gratis.
- **Motorer:** en egen vektoriserad motor för snabb research och NautilusTrader för händelsestyrd validering.
- **Gränssnitt:** en mörk terminal med kommandofält, dockbara paneler, bevakningslistor, strategilabb, resultatrapporter och innehav.

## Arkitektur

```
Tiingo (huvudkälla) ─┐
                     ├─> Nattlig synk + kvalitetskontroll ─> Datasjö (Parquet + DuckDB)
yfinance (kontroll) ─┘                                              │
                                              ┌─────────────────────┴─────────────────────┐
                                     Vektoriserad motor                           NautilusTrader
                                              └─────────────────────┬─────────────────────┘
                                                       API och jobbkö (FastAPI, Postgres)
                                                                    │
                                                          Terminalen (React)
```

## Dokumentation

- [CONTRIBUTING.md](CONTRIBUTING.md): arbetssätt, branchar, commits, krav på kod och definition of done
- [Arkitekturbeslut (ADR)](docs/adr/README.md):
  - [0001 Hybridarkitektur](docs/adr/0001-hybridarkitektur.md)
  - [0002 Datakällor och kostnad](docs/adr/0002-datakallor-och-kostnad.md)
  - [0003 Datasjö](docs/adr/0003-datasjo.md)
  - [0004 Backtestkonventioner](docs/adr/0004-backtestkonventioner.md)
- [Universum](docs/universum.md): hur instrumentlistor definieras och läggs till
- [Datakällor](docs/datakallor.md): allowlist, budgetvakt och omförsök för all nätverkstrafik
- [Datasjön](docs/datasjo.md): versionerade ögonblicksbilder, justering och läsning
- [Data-API](docs/api.md): endpoints, priser och TypeScript-typer för frontend
- [Terminalen](docs/terminal.md): kommandon, paneler, strategilabbet och kortkommandon
- [Backtester](docs/backtest.md): köra strategier, svep, nyckeltal, rapporten, två motorer och backtest-API:t
- [Validering](docs/validering.md): walk-forward, deflated Sharpe, motorjämförelsen och den avskilda testperioden, och hur de tolkas
- [Körregistret](docs/korregister.md): sparade körningar, resultatfiler, återskapning och migreringar
- [KOSTNAD.md](KOSTNAD.md): varför allt är gratis, licenser och beroenden

## Principer

1. **Inget får kosta pengar.** Se [KOSTNAD.md](KOSTNAD.md).
2. **Varje körning går att återskapa exakt.** Kod, dataversion och parametrar sparas.
3. **Data ändras aldrig i efterhand.** Varje synk blir en ny version.
4. **Inga hemligheter i repot.** API-nycklar ligger i `.env`, som git ignorerar.

## Kom igång på Mac

**Det du behöver:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (gratis för personligt bruk) och git.

```bash
git clone https://github.com/linupet/Quant-terminal.git
cd Quant-terminal
cp .env.example .env      # byt gärna POSTGRES_PASSWORD; .env checkas aldrig in
make up                   # bygger och startar Postgres, backend och terminalen
```

> **Hittar Terminal inte `docker`?** Docker Desktop kan lägga kommandot i `~/.docker/bin`. Lägg till det i sökvägen:
> ```bash
> echo 'export PATH="$HOME/.docker/bin:$PATH"' >> ~/.zshrc && source ~/.zshrc
> ```

Öppna sedan **http://localhost:8080**. Hälsokontrollen finns på http://localhost:8080/health och API-dokumentationen på http://localhost:8080/api/docs.

**Hämta data första gången** (kräver `TIINGO_API_KEY` i `.env`):

```bash
docker compose exec backend qt data sync     # cirka 37 anrop mot Tiingo och 37 mot Yahoo
docker compose exec backend qt data status
```

Därefter sköter tjänsten `sync` en uppdatering per dygn.

| Kommando | Gör |
|---|---|
| `make up` | Bygger och startar allt, väntar tills alla tjänster är friska |
| `make ps` | Visar status |
| `make logs` | Följer loggarna |
| `make down` | Stoppar allt. Databasen och datasjön finns kvar i Docker-volymer |

Allt binds till `127.0.0.1`, så ingenting nås från andra datorer på nätverket.

## Utveckling utan Docker

Kräver [uv](https://docs.astral.sh/uv/), Node 22 och [pnpm](https://pnpm.io/) (`corepack enable`).

```bash
make setup         # installerar allt och aktiverar pre-commit
make check         # samma kontroller som CI: kodstil, typer, tester, bygge, hemligheter, licenser
make licenses V=1  # licensrapport för alla beroenden
make dev-backend   # API på http://localhost:8000 (läser .env i roten)
make dev-frontend  # terminalen på http://localhost:5173
```

Kör `make help` för alla kommandon.

## Struktur

```
backend/    Python 3.13 – API, datalager, motorer (paketet quant_terminal)
frontend/   React + TypeScript – terminalen
```
