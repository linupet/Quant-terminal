# Validering av strategier

En backtest som ser bra ut är inte bevis för att strategin fungerar. Med tillräckligt många prövade varianter hittar man alltid någon som ser bra ut av ren tur. Terminalen har fyra verktyg för att skilja förmåga från tur, och de används i den här ordningen.

## Arbetsgång

1. **Utveckla och svep på data före 2025.** Allt i labbet, svepen och backtesterna slutar automatiskt dagen före den avskilda testperioden.
2. **Kör walk-forward** (`WF momentum`). Om strategin bara fungerar när parametrarna väljs i efterhand syns det här.
3. **Läs rapporten** (`REPORT <id>`), och särskilt deflated Sharpe. Den tar hänsyn till hur många varianter du har prövat.
4. **Jämför motorerna** i körningen (JÄMFÖR MOTORER). Då syns om bråkdelar av aktier eller kostnadsmodellen gör resultatet bättre än det kan bli i verkligheten.
5. **Titta på testperioden en enda gång**, när strategin och parametrarna är bestämda: `qt bt run momentum --param ... --holdout`.

Om strategin ändras efter steg 5 är testperioden förbrukad för den strategin, och terminalen varnar för det.

## Walk-forward

`WF <strategi>` i terminalen, eller `qt bt wf run` på kommandoraden. Se [Backtester](backtest.md#walk-forward) för alla flaggor.

Perioden delas i fönster, till exempel 36 månaders träning och 12 månaders test. I varje fönster väljs den bästa varianten ur rutnätet på träningsperioden. Den körs sedan på testperioden direkt efter, som valet inte har sett. Kurvan som visas består bara av testperioderna.

| Mått | Så tolkas det |
|---|---|
| **Sharpe utanför urvalet** | Det som räknas. Jämför med Sharpe för samma strategi i en vanlig backtest: skillnaden är ungefär hur mycket valet av parametrar har lånat från framtiden. |
| **Effektivitet** | Sharpe utanför urvalet delat med snittet av de valda varianternas Sharpe i träningen. Över 0,5 är rimligt, nära 1 är bra, och under 0,5 ger en varning. |
| **Olika val** | Hur många olika varianter som valdes. Om en ny variant väljs i varje fönster är parametrarna inte stabila, och det bästa valet i efterhand är troligen tur. |
| **Fönstertabellen** | Ett enstaka dåligt fönster är normalt. Om testperioderna växelvis är bra och dåliga, eller blir sämre över tid, är det en varningssignal. |

Varje testperiod börjar utan innehav, så kurvan innehåller köpet i början av varje fönster. Det gör den något försiktig.

## Hur säker är Sharpe?

Rapporten och `qt bt show` visar tre mått.

- **PSR** är sannolikheten att den verkliga Sharpe är över 0. Den tar hänsyn till hur lång serien är, och till att negativ skevhet och tjocka svansar gör en uppmätt Sharpe mindre säker.
- **DSR** (deflated Sharpe) är sannolikheten att den verkliga Sharpe är över den högsta Sharpe som den bästa av alla dina prövade varianter skulle få av ren tur. Antalet varianter räknas automatiskt ur registret: backtester, svep och walk-forward.
- **Minsta mätperiod** är hur många år som behövs för att PSR ska bli 95 %.

| PSR | DSR | Betyder |
|---|---|---|
| under 95 % | – | Serien är för kort eller för ojämn för att säga något. |
| över 95 % | under 95 % | Strategin är troligen bättre än noll, men inte säkert bättre än vad dina många försök kan ge av tur. Gå vidare till walk-forward och testperioden. |
| över 95 % | över 95 % | Resultatet håller även med hänsyn till antalet försök. |

DSR blir strängare med tiden. Varje ny variant som prövas höjer tröskeln, också för gamla körningar av samma strategi. Det är avsiktligt, eftersom det är det totala antalet försök som avgör hur mycket tur som kan ligga bakom det bästa resultatet.

## Två motorer

Den vektoriserade motorn räknar med bråkdelar av aktier och kostnader som andel av handlat värde. NautilusTrader handlar hela aktier, med en kassa som aldrig får bli negativ och avgift på varje affär. Se [Backtester](backtest.md#andra-motorn-nautilustrader).

JÄMFÖR MOTORER i körningen, eller `qt bt check-engines <id>`, kör om körningen i den andra motorn och jämför. Gränserna står i `config/validation.toml`. Med 1 000 000 USD i startkapital skiljer motorerna normalt mindre än en hundradels procentenhet i CAGR.

| Varning | Trolig orsak | Gör så här |
|---|---|---|
| CAGR eller kapitalkurvan skiljer | Hela aktier med litet kapital eller dyra aktier | Pröva `--capital` högre, eller färre bolag i portföljen |
| Kostnaderna skiljer | Många små affärer, där avrundning till cent väger tungt | Ombalansera mer sällan, eller med ett band |
| Korrelationen är låg | Något i strategin eller datan, som ett pris som saknas | Kontrollera med `qt bt lookahead` och datakvaliteten |

## Avskild testperiod

Data från 2025-01-01 är avskild (`config/validation.toml`). Den används inte av labbet, svepen eller walk-forward. Terminalen visar i labbet, walk-forward och körningen om testperioden är orörd för strategin eller hur många gånger den har använts.

- `qt bt run ... --holdout` tar med testperioden. Varje sådan körning registreras som en titt, med parametrar och kodhash.
- Efter mer än en titt för samma strategi visas en varning. Testperioden är då inte längre ett oberoende test, eftersom strategin kan ha anpassats efter vad den visade.
- Flytta aldrig gränsen bakåt för att få mer utvecklingsdata. Flytta den framåt först när en ny period har gått, och då blir den nya delen en ny testperiod.

`qt bt holdout` visar alla tittar.
