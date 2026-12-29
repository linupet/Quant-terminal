# Backtester

Så testar du en strategi mot historiken: från kommandoraden, med svep över parametrar och via API:t. Konventionerna står i [ADR-0004](adr/0004-backtestkonventioner.md) och registret i [Körregistret](korregister.md).

## Kom igång

Datasjön och databasen finns i Docker, så kommandona körs i backend-containern:

```sh
docker compose exec backend qt bt strategies                 # strategier och parametrar
docker compose exec backend qt bt run momentum               # kör med standardvärden
docker compose exec backend qt bt run momentum --param top_n=3 --param lookback=126
docker compose exec backend qt bt list                       # sparade körningar
docker compose exec backend qt bt show <id>                  # en körning i detalj
docker compose exec backend qt bt reproduce <id>             # kör om och jämför byte för byte
```

Varje körning sparas automatiskt med id, inställningar, nyckeltal och resultatfiler.

## Inställningar för alla körningar

| Flagga | Standard | Betydelse |
|---|---|---|
| `--param namn=värde` | strategins standard | Parameter, kan upprepas. Okända namn och värden utanför gränserna ger fel. |
| `--start` | hela historiken | Första handelsdag, `ÅÅÅÅ-MM-DD`. Signalerna får använda all äldre data (uppvärmning), så handeln börjar direkt på startdagen med det senaste beslutet. |
| `--end` | senaste dagen | Sista dag. Data efter den används aldrig. |
| `--snapshot` | senaste godkända | Datasjöns version |
| `--delay` | 1 | Handelsdagar mellan signal och handel, minst 1 |
| `--commission-bps`, `--slippage-bps` | 1 och 5 | Kostnad i baspunkter på handlad andel av portföljen |
| `--max-gross` | 1,0 | Högsta summa av absoluta vikter |
| `--allow-short` | nej | Tillåt negativa vikter. Sätts automatiskt för strategier som blankar. |
| `--benchmark`, `--no-benchmark` | SMH | Referens för beta, alfa, tracking error och information ratio |

## Strategierna

| Namn | Idé | Viktiga parametrar |
|---|---|---|
| `momentum` | De N bolag som stigit mest från ett år till en månad före beslutet, lika vikt, ombalansering första handelsdagen varje månad | `lookback` 252, `skip` 21, `top_n` 5 |
| `relativ_styrka` | Håll SMH när kvoten SMH/SPY (eller SMH:s pris, `mode=absolut`) ligger över sitt glidande medelvärde, annars kassa | `sma_days` 200, `mode`, `band` |
| `parhandel` | Blanka det dyra och köp det billiga av två bolag när z-värdet för log-spreaden är stort, stäng när det normaliserats | `a` AMAT, `b` LRCX, `window` 60, `entry_z` 2, `exit_z` 0,5, `stop_z` 4 |

En ny strategi skrivs som en klass i `backend/src/quant_terminal/backtest/strategies/` och registreras med `@register`. Den måste klara kontrollen av framåtblickande (se nedan).

## Nyckeltalen

| Nyckeltal | Definition |
|---|---|
| CAGR | Årlig avkastning, geometrisk, 252 handelsdagar per år |
| Volatilitet | Standardavvikelse för dagsavkastningen × √252 |
| Sharpe | Medelavkastning / standardavvikelse × √252, med riskfri ränta 0 % (kassa ger 0 % i motorn) |
| Sortino | Som Sharpe, men delat med nedsidesavvikelsen |
| Max drawdown | Största fallet från en tidigare topp, räknat från startkapitalet |
| Calmar | CAGR / \|max drawdown\| |
| Omsättning per år | Summan av handlade andelar per år (2,0 = hela portföljen byts en gång) |
| Andel vinstdagar | Bland dagar med avkastning skild från noll |
| Beta, alfa | Mot referensen. Alfa är i årstakt. |
| Tracking error, information ratio | Spridningen i, och årstakten för, avkastningen utöver referensen |

Ett nyckeltal som inte går att räkna, till exempel Sharpe för en serie helt utan variation, visas som `-` och förklaras under tabellen.

## Andra motorn: NautilusTrader

```sh
docker compose exec backend qt bt run momentum --engine nautilus
docker compose exec backend qt bt run momentum --engine nautilus --capital 250000
```

Samma strategi och samma målvikter körs i [NautilusTrader](https://nautilustrader.io) (LGPL-3.0, gratis), en händelsestyrd motor. Skillnaderna mot den vektoriserade motorn:

| | Vektoriserad | NautilusTrader |
|---|---|---|
| Aktier | Bråkdelar | Hela aktier |
| Kassa | Får räcka exakt | Får aldrig bli negativ. Avgifterna för dagens alla affärer räknas in innan köpen storleksbestäms. |
| Kostnader | Andel av handlat värde | Avgift på varje fyllnad, avrundad till cent |
| Startkapital | Spelar ingen roll | 1 000 000 USD om inget annat anges |
| Blankning | Negativa vikter | Marginalkonto |

Tidsreglerna är desamma: beslut vid stängning dag *t* handlas till stängningskursen dag *t* + `delay_days`. Försäljningar läggs före köp. Körningen sparas i registret med motorn och startkapitalet, kan köras om med `qt bt reproduce`, och har en egen motorhash (adaptern och Nautilus-versionen).

Om mer än en halv procentenhet i snitt inte blev investerad, till exempel med litet kapital och dyra aktier, varnar körningen. Om Nautilus skulle avbryta i förtid blir det ett fel, inte ett ofullständigt resultat.

Paketet är ett valfritt beroende. Det finns alltid i Docker-avbilden. Lokalt installeras det med `make setup-nautilus` (Linux, eller macOS 26 och senare).

### Jämför motorerna

```sh
docker compose exec backend qt bt check-engines <id>
docker compose exec backend qt bt check-engines <id> --capital 250000
```

En sparad körning körs om i den andra motorn (NautilusTrader för en vektoriserad körning, och tvärtom) med samma data, parametrar och inställningar. Det fungerar även för gamla körningar, så länge datasjöns version finns kvar. Jämförelsen visar total avkastning, CAGR, Sharpe, kostnader och omsättning sida vid sida, korrelationen mellan dagsavkastningarna och den största skillnaden i kapitalkurvan.

Gränserna står i `config/validation.toml` under `[engine_check]`:

| Gräns | Standard |
|---|---|
| `max_cagr_difference` | 0,5 procentenheter per år |
| `min_correlation` | 0,995 |
| `max_equity_difference` | 2 % någon dag |
| `max_cost_difference` | 25 % av de summerade kostnaderna |

Över en gräns visas en varning med vanliga orsaker (hela aktier, kassan vid köp, små affärer, blankning), och kommandot avslutas med 1. Jämförelsen sparas med körningen och syns i `qt bt show` och i API:t (`engine_check`). I API:t körs den med `POST /api/backtests/{id}/engine-check`.

## Resultatrapport

```sh
docker compose exec backend qt bt report <id>
docker compose exec backend qt bt report <id> --json   # allt, även rullande mått och affärer
```

Rapporten räknas ur körningens sparade resultatfiler och samma version av datasjön. Ingenting körs om, så den fungerar även för gamla körningar.

| Del | Innehåll |
|---|---|
| Månader och år | Sammansatt avkastning per kalendermånad och år, för strategin och referensen |
| Rullande mått | Sharpe, volatilitet och beta mot referensen över 6 och 12 månader (126 och 252 dagar) |
| Drawdowns | De fem djupaste perioderna: topp, botten, återhämtning och antal handelsdagar |
| Bidrag | Hur mycket varje ticker bidrog till bruttoavkastningen, med snittvikt och antal dagar |
| Positioner | Varje sammanhängande innehav: in, ut, snittvikt, tickerns egen avkastning och bidraget |
| Affärer | Varje ändrad vikt med pris, handlad andel och kostnad, och en summering per handelsdag |

Bidragen länkas med Cariños metod. Det dagliga bidraget är vikten vid föregående stängning gånger tickerns avkastning, och dagarna vägs så att summan av alla bidrag blir exakt den sammansatta bruttoavkastningen. Skillnaden mellan brutto och netto visas som kostnader.

Om versionen av datasjön har tagits bort visas rapporten ändå, men utan bidrag, priser och referens.

## Avskild testperiod

Slutet av datan, från 2025-01-01, är en **testperiod** som strategierna inte får utvecklas mot. Gränsen står i `config/validation.toml`.

- `qt bt run`, svep och walk-forward slutar dagen före testperioden. Utskriften säger det, och körningen sparas med det slutdatumet.
- Ett start- eller slutdatum inne i testperioden ger ett fel i stället för att tyst klippas.
- `qt bt run ... --holdout` (eller `"holdout": true` i API:t) tar med testperioden. Varje sådan körning registreras som en **titt**, med strategi, parametrar och kodhash.
- Efter mer än en titt för samma strategi visas en varning. Om strategin har ändrats efter att man såg testperioden kan den vara anpassad till den, och testperioden är då inte längre ett oberoende test.
- Svep på testperioden är inte tillåtna. Välj variant före testperioden och kör den en gång med `--holdout`.
- `qt bt holdout [strategi]` och `GET /api/backtests/holdout` visar gränsen och alla tittar.

Gamla körningar påverkas inte. De sparades med sitt eget slutdatum och körs om precis som de gjordes.

Arbetsgång: utveckla och svep före 2025, kontrollera med walk-forward, och titta på testperioden en gång när strategin är bestämd.

## Hur säker är Sharpe?

`qt bt show` och rapporten visar tre mått på hur mycket man kan lita på en körnings Sharpe.

| Mått | Betyder |
|---|---|
| **PSR** (probabilistic Sharpe) | Sannolikheten att den verkliga Sharpe är över 0, med hänsyn till hur lång serien är och hur ojämn avkastningen är. Negativ skevhet och tjocka svansar sänker den. |
| **DSR** (deflated Sharpe) | Samma, men jämfört med den högsta Sharpe som den bästa av alla prövade varianter skulle få av ren tur. Antalet varianter hämtas ur registret, och spridningen ur svepen och körningarna. |
| **Minsta mätperiod** | Hur lång serien behöver vara för att PSR ska bli 95 %. |

En tumregel är att se DSR under 95 % som ett tecken på att resultatet kan vara tur. Pröva då strategin på data som inte har använts, i testperioden eller med walk-forward.

DSR blir strängare med tiden. Varje ny variant som prövas höjer tröskeln, också för gamla körningar av samma strategi. Det är avsiktligt: det är det totala antalet försök som avgör hur mycket tur som kan ligga bakom det bästa resultatet.

Formlerna kommer från Bailey och López de Prado (2012 och 2014), och testerna kontrollerar att räkneexemplet i artikeln ger samma svar (DSR 0,9004). Sharpe räknas per dag i formlerna och visas i årstakt.

## Parametersvep

```sh
docker compose exec backend qt bt sweep momentum --grid lookback=126:252:21 --grid top_n=3,5,8 --param skip=21
```

- `--grid namn=värden` som lista (`3,5,8`) eller intervall `start:stopp:steg`, där stoppet ingår om steget når dit.
- `--param` låser en parameter till ett värde.
- `--workers` sätter antal processer (standard: alla kärnor), `--top` hur många som visas och `--by` sorteringen (standard `sharpe`).

Hela resultattabellen sparas, och varje variant räknas i registret. Svepet varnar när 20 eller fler varianter av strategin har prövats totalt: ju fler varianter, desto troligare är det att den bästa bara hade tur. Pröva den bästa på en period som inte ingick i svepet.

## Walk-forward

```sh
docker compose exec backend qt bt wf run momentum --grid lookback=126,189,252 --grid top_n=3,5,8 --param skip=21
docker compose exec backend qt bt wf list
docker compose exec backend qt bt wf show <id>
docker compose exec backend qt bt wf reproduce <id>
```

Perioden delas i fönster. I varje fönster väljs den bästa varianten ur rutnätet på **träningsperioden**, och den körs sedan på **testperioden** direkt efter, som valet inte har sett. Testperiodernas avkastning sätts ihop till en kurva utanför urvalet.

| Flagga | Standard | Betyder |
|---|---|---|
| `--train-months` | 36 | Träningsperiodens längd |
| `--test-months` | 12 | Testperiodens längd, och hur långt fönstret flyttas |
| `--anchored` | av | Växande träning från start, i stället för rullande |
| `--by` | `sharpe` | Måttet varianten väljs på: `sharpe`, `sortino`, `cagr`, `calmar`, `total_return` eller `max_drawdown` |

- **Ingen läcka:** valet görs på data som är avklippt vid träningsperiodens sista dag, så inget efter den kan påverka det, inte ens via en strategi som av misstag tittar framåt. Testerna kontrollerar det med en strategi som fuskar med flit.
- **Effektivitet** är Sharpe för kurvan utanför urvalet delat med snittet av de valda varianternas Sharpe i träningen. Nära 1 betyder att resultatet håller, och under 0,5 ger en varning.
- **Stabilitet:** utskriften visar hur många olika varianter som valdes. Om en ny variant väljs i varje fönster varnar analysen.
- Varje testperiod börjar utan innehav, så kurvan innehåller köpet i början av varje fönster. Det gör den något försiktig.
- Walk-forward slutar alltid före testperioden (se ovan), och alla varianter räknas i registret för deflated Sharpe.
- En sista testperiod som är kortare än 20 handelsdagar tas inte med.

## Kontroll av framåtblickande

```sh
docker compose exec backend qt bt lookahead momentum
```

Strategin körs om med framtiden borttagen och med framtiden kraftigt förvrängd. Besluten fram till varje brytdag måste bli exakt desamma. Varje strategi har dessutom ett test som kör kontrollen på syntetisk data.

## API

API:t nås på `http://localhost:8080/api/...` och dokumenteras interaktivt på `http://localhost:8080/api/docs`.

| Anrop | Svar |
|---|---|
| `GET /api/backtests/strategies` | Strategier med parametrar, standardvärden och gränser |
| `POST /api/backtests` | Kör en backtest och sparar den. Svarar med detaljerna (201). |
| `GET /api/backtests?strategy=&limit=` | Sparade körningar, nyast först |
| `GET /api/backtests/{id}` | Inställningar, nyckeltal, kapitalkurva med drawdown och slutinnehav |
| `POST /api/walkforwards` | Startar en walk-forward i bakgrunden (202). Förlopp över `/api/ws/walkforwards/{jobb}` eller `GET /api/walkforwards/jobs/{jobb}`. Samma kö som svepen: ett tungt jobb åt gången (409 annars). |
| `GET /api/walkforwards?strategy=` | Sparade walk-forward-analyser |
| `GET /api/walkforwards/{id}` | Fönster, valda varianter, nyckeltal utanför urvalet och kurvan med referensen |
| `GET /api/backtests/holdout?strategy=` | Testperiodens gräns och alla tittar, med varningar |
| `POST /api/backtests/{id}/engine-check` | Jämför körningen med den andra motorn och sparar jämförelsen. `503` om NautilusTrader saknas. |
| `GET /api/backtests/{id}/report` | Resultatrapporten (se ovan). `409` om körningen inte är klar. |

Exempel:

```sh
curl -s -X POST http://localhost:8080/api/backtests \
  -H 'Content-Type: application/json' \
  -d '{"strategy": "momentum", "params": {"top_n": 3}}'
```

Felaktiga parametrar ger `422` med en förklaring, till exempel `momentum: okända parametrar topn (tillgängliga: lookback, skip, top_n)`. Om datasjön saknar en godkänd version blir svaret `409`, och om databasen inte nås `503`.

Kommandoraden och API:t använder samma register, så en körning som startas på ena stället syns på det andra. TypeScript-typerna för frontend genereras med `make api-types`.

## Begränsningar att känna till

- **Överlevnadsbias.** Universumet bygger på dagens beståndsdelar i SMH och SOXX. Bolag som försvunnit saknas, så historisk avkastning blir för hög. Varningen följer med varje körning.
- **Handel till stängningskurs** dagen efter signalen, utan hänsyn till volym eller marknadspåverkan utöver slippage.
- **Kassa ger 0 %**, och blankning kostar inget utöver courtage och slippage (ingen låneavgift).
