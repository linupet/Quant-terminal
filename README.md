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

Öppna sedan **http://localhost:8080**. Hälsokontrollen finns på http://localhost:8080/health.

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
