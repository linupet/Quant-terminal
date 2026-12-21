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

## Synk

```bash
docker compose exec backend qt data sync            # nya dagar sedan senaste godkända version
docker compose exec backend qt data sync --full     # hela historiken igen (rättar retroaktiva ändringar)
docker compose exec backend qt data sync --no-control   # utan kontroll mot Yahoo
docker compose exec backend qt data status          # senaste synk, gällande version och budget
docker compose exec backend qt data verify          # kontrollsumma för alla versioner
```

Så går en synk till:

1. **Startdatum per ticker** blir dagen efter senast godkända dag. En ticker som aldrig hämtats får hela historiken.
2. **Hämtning från Tiingo**, ett anrop per ticker (37 för halvledaruniversumet, budget 40 per timme). Fel för en ticker stoppar inte de övriga. Tar budgeten slut hämtas resten vid nästa synk.
3. **En ny ögonblicksbild** skrivs om något nytt har kommit in. Annars händer ingenting.
4. **Kontroll mot Yahoo** för de senaste cirka 30 handelsdagarna. Fel hos Yahoo stoppar aldrig synken.
5. **Kvalitetskontrollerna** avgör om versionen godkänns. Är utfallet rött pekar `CURRENT` kvar på föregående version.
6. **Statusfilen** `data/state/sync_status.json` sparas, även om synken kraschar.

### Avbruten synk och evaluate

Synken skriver en lägesrad per ticker och fas, till exempel `tiingo NVDA   ok (6800 dagar) [1/37]` och `yahoo  ADI    0 avvikelser [1/37]`.

Om en synk avbryts, med Ctrl-C eller en krasch, efter att datan har skrivits men innan den kontrollerats, finns versionen kvar som **okontrollerad**. Nästa `qt data sync` **återupptar** den: den kontrolleras och godkänns först, utan att hämtas om, och sedan hämtas bara nya dagar.

En okontrollerad version återupptas bara om den är nyare än `CURRENT`, eller innehåller alla tickers i `CURRENT` och minst lika sena dagar. Mindre data kan aldrig ersätta mer. Versioner som redan har en kvalitetsrapport, alltså även röda, återupptas aldrig.

En befintlig version kan också kontrolleras och godkännas uttryckligen, **utan Tiingo-anrop**:

```bash
docker compose exec backend qt data evaluate --snapshot <id>               # med kontroll mot Yahoo
docker compose exec backend qt data evaluate --snapshot <id> --no-control  # utan Yahoo
```

`evaluate` vägrar om versionen saknar tickers eller dagar som `CURRENT` har, om inte `--force` anges.

### Schemalagd synk

Tjänsten `sync` i Docker Compose kör synken en gång per dygn efter `SYNC_AT` (standard 03:00) i tidszonen `SYNC_TZ` (standard Europe/Stockholm). Då har både amerikansk stängning och Tiingos uppdatering hunnit komma in.

- **Den första synken körs aldrig automatiskt.** Kör `qt data sync` manuellt en gång, så att du ser vad som händer.
- **Om datorn har sovit** över tiden körs synken när den vaknar.
- **Ett misslyckat försök görs om nästa dygn**, inte direkt, så att ett fel inte bränner budget.
- Loggar: `docker compose logs -f sync`.

## Kvalitetskontroller

En ny version godkänns bara om kvalitetskontrollerna inte ger några röda fynd. Trösklar och kvitteringar finns i [`config/quality.toml`](../config/quality.toml).

| Kontroll | Nivå | Vad den fångar |
|---|---|---|
| Ogiltigt pris | röd | Öppnings- eller stängningskurs ≤ 0 |
| Möjlig split saknas | röd | Råpriset hoppar med en vanlig splitkvot (2, 3, 4, 5, 8, 10, 20 eller omvänt) utan splitfaktor i datan. Det skulle förstöra justeringen. |
| Saknade handelsdagar | gul | Dagar i NYSE-kalendern (helgdagar borträknade) mellan tickerns första och sista dag, från `gap_check_from` (standard år 2000) |
| Extrem dagsavkastning | gul | Justerad dagsavkastning över `max_daily_return` (standard 40 %) |
| Inkonsekvent OHLC | gul | Low och high omsluter inte open och close |
| Slutar före övriga | gul | Tickern har ingen data till den senaste dagen, till exempel för att den är avnoterad |
| Ticker saknas helt | gul | Tickern finns i universumet men har ingen data |
| Avvikelse mot kontrollkälla | gul | Tiingo och Yahoo skiljer mer än toleransen |

**Röd** betyder att versionen inte godkänns, och `CURRENT` pekar kvar på föregående version. **Gul** betyder att versionen godkänns men flaggas. Fynd som gäller många dagar sammanfattas med antal och upp till fem exempel.

**Kvittering:** en känd och verklig händelse, till exempel ett äkta kursras på 50 % som liknar en split, kan kvitteras i `config/quality.toml` med ticker, datum, kontroll och en motivering på minst tio tecken. Den flaggas då inte längre.

Rapporten sparas som JSON i `data/state/quality/<snapshot>.json`. Visa den för en version med:

```bash
docker compose exec backend qt data quality                      # senaste godkända
docker compose exec backend qt data quality --snapshot <id>
```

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
