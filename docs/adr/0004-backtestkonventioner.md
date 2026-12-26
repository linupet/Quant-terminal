# ADR-0004: Backtestkonventioner

- **Status:** Beslutat
- **Datum:** 2026-12-21
- **Issue:** #37

## Sammanhang

Små och ofta outtalade val i en backtest kan ändra resultatet mer än själva strategin: när handeln sker, om vikterna driver mellan ombalanseringar, hur kostnader räknas och vad som händer med bolag som saknar pris. Valen måste vara gemensamma för alla strategier, uttryckta i kod och dokumenterade, så att resultat går att jämföra och granska.

## Beslut

1. **Data.** Strategier ser justerade priser (splittar och utdelningar) ur *en bestämd version* av datasjön. Avkastning är totalavkastning, alltså inklusive utdelningar. Tabellerna har en rad per handelsdag som finns i datan och en kolumn per ticker.

2. **Information och beslut.** En strategi returnerar målvikter för de dagar den vill ombalansera. Målvikten för dag *t* får bara bygga på data till och med stängningen dag *t*. Det kontrolleras automatiskt för varje strategi: all data efter ett antal brytdagar tas bort eller slumpas om, och vikterna fram till brytdagen måste bli identiska.

3. **Handel.** Målvikter beslutade vid stängning dag *t* handlas till stängningskursen nästa handelsdag (*t*+1), och ger avkastning från och med dag *t*+2. Fördröjningen kan ökas men aldrig sättas till noll. Att handla på samma stängningskurs som signalen bygger på förutsätter att signalen är känd före stängningen, och det antas inte.

4. **Drift.** Mellan ombalanseringar ändras vikterna med kurserna. Motorn ombalanserar aldrig tyst varje dag.

5. **Kostnader** är påslagna som standard: courtage 1 baspunkt och slippage 5 baspunkter, räknat på handlad andel av portföljen vid varje ombalansering. Båda kan ändras och redovisas alltid i resultatet.

6. **Kassa.** Den del av portföljen som inte är investerad ger 0 % tills riskfri ränta från FRED läggs till.

7. **Saknade priser.** En vikt i en ticker som saknar pris den dagen, till exempel före börsnoteringen, är ett fel som stoppar körningen. Strategin ansvarar för att bara välja handlade bolag.

8. **Exponering.** Summan av absoluta vikter får inte överstiga `max_gross`, som standard 1,0 (fullt investerad utan belåning). Negativa vikter, alltså blankning, är tillåtna bara om `allow_short` är satt.

9. **Startdag och uppvärmning** (tillagt i #51). En startdag anger när handeln börjar, inte vilken data strategin får se. Signalerna får använda all data före startdagen, så att till exempel ett års momentum eller ett glidande medelvärde på 200 dagar finns från första dagen. På första handelsdagen från och med startdagen tar portföljen det senaste beslut som fattats före den. Kapitalkurva och nyckeltal börjar den dagen, och referensen räknas från samma stängning som portföljens första köp. Körningar gjorda före #51 klippte datan vid startdagen och återskapas fortfarande så (kolumnen `warmup` i registret).

10. **Överlevnadsbias.** Universumet bygger på dagens beståndsdelar i SMH och SOXX. Varje resultat bär en varning om det tills historiska beståndsdelar finns (ADR-0002).

## Alternativ som övervägdes

| Alternativ | Varför inte valt |
|---|---|
| Handel på samma stängning som signalen | Vanligt i förenklade backtester men förutsätter att stängningskursen är känd före stängningen. Det ger systematiskt för bra resultat för korta signaler. |
| Daglig ombalansering till målvikt | Döljer drift, ger fel omsättning och kostnader, och avviker från hur en verklig portfölj beter sig |
| Inga kostnader som standard | Gör hög omsättning gratis och överskattar kortsiktiga strategier |
| Tyst nollställning av vikter utan pris | Döljer fel i strategier. Ett tydligt fel är bättre. |

## Konsekvenser

- **Positiva:** resultat från olika strategier går att jämföra, och de vanligaste fallgroparna (framåtblickande, gratis handel, dold ombalansering) är stängda som standard.
- **Negativa och risker:** resultaten blir något sämre än i många publicerade backtester. Det är avsiktligt. Handel på öppningskurs eller med volymbaserad slippage kommer först med den händelsestyrda valideringen i Fas 4.
- **Uppföljning:** pröva kostnadsnivåerna mot verkliga avgifter och spreadar när innehav och papperhandel finns (Fas 5).
