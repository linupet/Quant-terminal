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

## Kom igång (utveckling)

Kräver [uv](https://docs.astral.sh/uv/), Node 22 och [pnpm](https://pnpm.io/) (`corepack enable`). Docker Compose läggs till i issue #4.

```bash
make setup         # installerar allt och aktiverar pre-commit
make check         # samma kontroller som CI: kodstil, typer, tester, bygge, hemligheter, licenser
make licenses V=1  # licensrapport för alla beroenden
make dev-backend   # API på http://localhost:8000 (GET /health)
make dev-frontend  # terminalen på http://localhost:5173
```

Kör `make help` för alla kommandon.

## Struktur

```
backend/    Python 3.13 – API, datalager, motorer (paketet quant_terminal)
frontend/   React + TypeScript – terminalen
```
