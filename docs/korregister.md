# Körregistret

Varje backtest som körs sparas, så att den går att hitta, jämföra och återskapa exakt.

## Vad som sparas

**I Postgres, tabellen `runs`:** en rad per körning med

- id (samma form som datasjöns versioner, till exempel `20261226T193500Z-3f9a1c`), tid och status (`running`, `done` eller `failed`, med felmeddelande)
- strategi och parametrar, med standardvärdena ifyllda, plus en hash av dem
- universum, datasjöns version (snapshot), period och referens (standard SMH)
- `warmup`: om signalerna fick använda data före startdagen (alla körningar från #51). Äldre körningar har `false` och läses med datan klippt vid startdagen, så att de återskapas exakt som de gjordes.
- motorinställningar: fördröjning, courtage, slippage, `max_gross` och `allow_short`
- git-commit, en hash av strategins källkod och en hash av motorns källkod (marknadsdata, motor och nyckeltal)
- nyckeltal, varningar (till exempel överlevnadsbias) och en SHA-256 av resultatfilerna

**På disk, under `data/runs/<id>/`:**

| Fil | Innehåll |
|---|---|
| `returns.parquet` | Netto- och bruttoavkastning, kapitalkurva, omsättning och kostnad per dag |
| `weights.parquet` | Innehav per ticker vid dagens slut |
| `trades.parquet` | Varje affär: dag, ticker, vikt före och efter, handlad andel |

**Tabellen `strategy_trials`:** varje parameteruppsättning som har testats för en strategi, en gång per variant. Både enskilda körningar och svep (#42) registreras. Antalet behövs för deflated Sharpe i Fas 4: ju fler varianter som har prövats, desto högre måste den bästa Sharpe-kvoten vara för att inte bero på tur.

**Tabellen `sweeps`:** ett parametersvep per rad: rutnät, snapshot, motorinställningar, antal varianter och misslyckade, tid, antal processer, den bästa varianten efter Sharpe och det totala antalet prövade varianter för strategin. Resultattabellen, en rad per variant med nyckeltal, ligger i `data/runs/sweeps/<id>/results.parquet`.

## Parametersvep

Ett svep kör en strategi över alla kombinationer i ett rutnät, parallellt på alla kärnor. Rutnätet skrivs som `namn=värden`, antingen som lista (`top_n=3,5,8`) eller som intervall `start:stopp:steg` (`lookback=60:252:21`, där stoppet ingår om steget når dit).

- Ordningen är fast (parametrarna sorteras efter namn) och beräkningarna saknar slump, så samma svep ger samma tabell varje gång, oavsett antal processer.
- En variant som inte går att köra, till exempel `skip` större än `lookback`, får sitt fel i kolumnen `error` och stoppar inte svepet.
- Svepet varnar när 20 eller fler varianter av strategin har prövats totalt, och varnar tydligare vid 200. Ju fler varianter, desto troligare är det att den bästa bara hade tur.
- 1 000 varianter av momentum på 37 bolag och cirka 6 500 dagar tar omkring 23 sekunder på två kärnor. CI kontrollerar att det håller sig under 60 sekunder.

## Återskapning

En körning bestäms helt av det som står i registret. Datasjöns versioner ändras aldrig, så samma version, kod och inställningar ger samma resultat byte för byte. `reproduce` kör om och jämför filerna:

- **identisk:** alla tre filer är exakt lika och SHA-256 stämmer
- **skiljer sig:** de filer som skiljer sig listas
- dessutom flaggas om strategins eller motorns kod har ändrats sedan körningen

Från kommandoraden kommer detta i #43 (`qt bt show`, `qt bt reproduce`).

## Migreringar

Schemat hanteras med Alembic. Migreringarna ligger i `backend/src/quant_terminal/db/migrations/` och skrivs för hand.

- I Docker körs `qt db upgrade` automatiskt varje gång backend startar, innan API:t tar emot anrop.
- `qt db status` visar databasens migrering jämfört med koden.
- En ändring i `db/models.py` kräver en ny migrering. Testet `test_migreringarna_stammer_med_modellerna` fångar en glömd migrering.

## Tester

Registertesterna körs mot SQLite lokalt. I CI (Linux) startas en riktig Postgres, och testerna körs mot den via `QT_TEST_DATABASE_URL`. `QT_REQUIRE_POSTGRES=1` gör att testerna fallerar om Postgres saknas där den krävs. Lokalt mot en egen Postgres:

```sh
QT_TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/testdb uv run pytest tests/test_registry.py
```

Testerna tömmer databasen, så använd en separat testdatabas.
