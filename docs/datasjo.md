# Datasjön

Prisdata lagras som versionerade ögonblicksbilder i Parquet och läses med DuckDB. Bakgrunden finns i [ADR-0003](adr/0003-datasjo.md).

## Layout

```
data/lake/tiingo/daily/
  snapshot=20261221T181530Z-3f9a1c/
    prices.parquet     alla tickers: råpriser, utdelning, splitfaktor och källans adjClose
    manifest.json      rader, tickers, period, föregående version, SHA-256
  CURRENT              id för senaste godkända ögonblicksbild
  .lock                hindrar två samtidiga skrivningar
```

I Docker ligger datasjön i volymen `datalake`, monterad på `/app/data`.

## Principer

- **En ögonblicksbild ändras aldrig.** Varje skrivning skapar en ny, komplett version: föregående godkända version plus nya rader. En ny rad för samma ticker och dag ersätter den gamla, så att en omhämtning kan rätta historik.
- **Atomisk skrivning.** Allt skrivs till en temporär katalog som byter namn först när den är komplett. Ett fel lämnar inga rester och rör aldrig `CURRENT`.
- **Godkännande är ett eget steg.** `CURRENT` uppdateras bara när kvalitetskontrollerna (#11) har godkänt en version. Pekaren byts atomiskt.
- **Kontrollsumma.** Varje Parquet-fil har en SHA-256 i manifestet, och `approve` och `verify` stoppar om filen har ändrats.
- **Validering före skrivning.** Dubbla rader för samma ticker och dag, samt negativa priser, volymer och faktorer, stoppas.

## Justering

Råpriser och händelser lagras som de rapporterats. Justerade priser räknas fram vid läsning:

    f_i = (1 / split_i) × (1 − div_i / (close_{i−1} / split_i))
    justerat_i = rå_i × Π f_j för alla dagar j efter i

- `adj_open`, `adj_high`, `adj_low` och `adj_close` justeras för splittar och utdelningar. `adj_volume` justeras bara för splittar.
- Justeringen gäller relativt ögonblicksbildens sista dag, precis som källornas egna justerade kurser. Händelser efter det `end` du läser till påverkar alltså resultatet.
- Facit i testerna: 402 × (1 − 0,5/402) / 4 = 100,375. Det stämmer både med handräkningen och med `adjClose` i den syntetiska fixturen.

## Läsa data i Python

```python
from quant_terminal.data.lake import DataLake
from quant_terminal.settings import get_settings

lake = DataLake(get_settings().lake_dir)
df = lake.prices(["NVDA", "AMD"], start=date(2020, 1, 1))   # senaste godkända
df = lake.prices(["NVDA"], snapshot="20261221T181530Z-3f9a1c")  # exakt version
lake.latest_day_by_ticker()                                   # för inkrementell synk
```

## Kommandon

```bash
docker compose exec backend qt data snapshots   # alla versioner, * = godkänd
```
