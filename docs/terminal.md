# Terminalen

Terminalen öppnas på http://localhost:8080 när miljön körs (`make up`). Den nås bara från den egna datorn och hämtar ingenting från internet: typsnitt, grafer och editor är paketerade med appen.

## Kommandofältet

Skriv i fältet överst. `/` eller Ctrl+K hoppar dit, Esc lämnar. Gemener och versaler tolkas lika.

| Kommando | Öppnar |
|---|---|
| `NVDA GO` (eller bara `NVDA`) | Graf för en ticker |
| `BT momentum` | Formulär för en ny backtest |
| `RUNS` | Sparade körningar |
| `RUN <id>` | En körning i detalj |
| `REPORT <id>` (eller `RAPPORT <id>`) | Resultatrapporten för en körning |
| `WATCH` | Bevakningslistan |
| `STATUS` | Datasjön, kvalitet och budget |
| `LAB [strategi]` | Strategilabbet med svep |
| `WF [strategi]` | Walk-forward |
| `LAYOUT RESET` | Standardlayouten |
| `HELP` eller `?` | Alla kommandon och kortkommandon |

Förslag visas medan du skriver: tickers med bolagsnamn, strategier efter `BT` och `LAB`, och kommandon. Pil upp och ner väljer förslag, eller bläddrar bland tidigare kommandon när inga förslag visas. Tab fyller i, Enter utför.

## Paneler

Panelerna kan dras, delas, läggas som flikar och ändras i storlek. Layouten sparas i webbläsaren och kommer tillbaka nästa gång. STANDARDLAYOUT i toppfältet, eller `LAYOUT RESET`, återställer den.

| Panel | Innehåll |
|---|---|
| **Bevakning** | Universumets bolag och referenser: senaste kurs, avkastning 1D, 1M, i år, 1Y och 3M, avstånd från 52-veckorstoppen, volym. Sortera på kolumnerna, filtrera med fältet eller på typ. Klick på en rad öppnar grafen. |
| **Graf** | Candlesticks och volym. Period 1M till MAX, justerade (JUST) eller ojusterade (RÅ) priser. |
| **Körningar** | Alla körningar i registret, från terminalen och från `qt bt run`. Markera två eller fler med kryssrutan och tryck JÄMFÖR. |
| **Körning** | Kapitalkurva mot referensen (SMH), drawdown, nyckeltal, slutinnehav och alla inställningar, inklusive motor, kodhash och testperiodens status. JÄMFÖR MOTORER kör om körningen i NautilusTrader och jämför. |
| **Rapport** | Kapitalkurva mot SMH och drawdown, rullande Sharpe (6 och 12 månader), avkastning per månad som värmekarta, de djupaste drawdowns, hur säker Sharpe är (PSR och deflated Sharpe), bidrag per ticker, och alla positioner och affärer. Öppnas med RAPPORT i körningen eller `REPORT <id>`. |
| **Ny backtest** | Formulär byggt från strategins parametrar. Fel visas vid fältet de gäller. |
| **Jämförelse** | Flera kapitalkurvor i samma graf och nyckeltal sida vid sida. |
| **Datastatus** | Aktuell version av datasjön, senaste synk, budget per källa, kvalitetsfynd och alla versioner. |
| **Labb** | Strategins källkod, svepets inställningar och resultat (se nedan). |
| **Walk-forward** | Rutnät och fönster som JSON, start med förlopp, kurvan utanför urvalet mot SMH, fönstren med vald variant och Sharpe in och ut, och effektiviteten. Se [Validering](validering.md). |

Statusraden längst ned visar datasjöns version, kvalitet, senaste synk och budgeten för Tiingo och Yahoo. Den blir röd om backend slutar svara.

## Skriva ut en rapport

SKRIV UT i rapporten, eller Cmd+P, skriver ut rapporten för sig, i svart på vitt, utan resten av terminalen. Välj **Spara som PDF** i utskriftsdialogen för en fil att skicka vidare. Graferna ritas om som enkla linjer för utskrift, så de finns med direkt. Är flera rapporter öppna skrivs den ut som användes senast.

I värmekartan står varje månads avkastning alltid som text. Färgen är bara ett stöd, och texten har minst 4,5:1 i kontrast även i de starkaste cellerna.

## Strategilabbet

`LAB momentum` öppnar labbet för en strategi.

- **Källkoden** till vänster är skrivskyddad. Den är exakt den kod som körs och hashas i registret.
- **Svepet** till höger redigeras som JSON och kontrolleras medan du skriver mot strategins parametrar: okända namn, fel typ och värden utanför gränserna markeras. `grid` anger värden att pröva, och `params` anger fasta värden:

  ```json
  {
    "grid": { "lookback": [126, 189, 252], "top_n": [3, 5, 8] },
    "params": { "skip": 21 },
    "start": "2010-01-01",
    "benchmark": "SMH"
  }
  ```

- **KÖR SVEP** startar svepet i backend. Förloppet visas medan det körs, över WebSocket. Svepet sparas i registret precis som `qt bt sweep` och ger samma tabell.
- **Resultatet** sorteras efter Sharpe. Markera en rad och tryck KÖR VALD VARIANT för att köra den som en vanlig backtest med graf och nyckeltal.
- Labbet varnar när många varianter av strategin har prövats. Ju fler varianter, desto troligare är det att den bästa bara hade tur.

Labbet kör aldrig kod som skrivs i webbläsaren. Nya strategier skrivs i repot (`backend/src/quant_terminal/backtest/strategies/`), med tester och kontroll av framåtblickande, så att allt som körs är granskat och versionerat.

## Säkerhet

API:t svarar bara på anrop från terminalen själv: kända värdnamn, samma ursprung för ändrande anrop och WebSocket, och JSON (se [API](api.md#skydd-mot-andra-webbsidor-54)). En annan webbsida du besöker kan alltså inte starta körningar eller svep.

## Om något inte fungerar

| Det du ser | Gör så här |
|---|---|
| BACKEND SVARAR INTE i statusraden | `docker compose ps` och `docker compose logs backend` |
| ”Datasjön har ingen godkänd version” | `docker compose exec backend qt data sync` |
| ”databasen är inte uppdaterad” | `docker compose restart backend` (migreringarna körs vid start) |
| Layouten ser konstig ut efter en uppdatering | STANDARDLAYOUT i toppfältet |
| Svepets förlopp syns inte | Svepet fortsätter ändå. Resultatet visas när det är klart, och ligger kvar i `qt bt list` och labbet. |

## Utveckling

`make dev-backend` och `make dev-frontend` startar backend och frontend lokalt med omladdning. Utvecklingsservern skickar `/api` vidare till backend på port 8000, eller till `QT_API_TARGET`.

Testerna:

- `make check` kör alla enhets- och komponenttester. Grafer och editor ersätts med attrapper, eftersom testmiljön saknar canvas och workers.
- `cd frontend && pnpm run e2e` kör röktesterna i Chrome mot en körande terminal (standard http://127.0.0.1:8080, eller `E2E_BASE_URL`). De kräver inga fel i konsolen och inga anrop till andra värdar. CI kör dem mot Docker-miljön.
