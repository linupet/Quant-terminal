# ADR-0001: Hybridarkitektur med egen vektoriserad motor och NautilusTrader

- **Status:** Beslutat
- **Datum:** 2026-12-21
- **Issue:** #5

## Sammanhang

Plattformen ska användas för att ta fram och testa kvantitativa strategier med samma krav som i en fond. Två behov drar åt olika håll:

1. **Research:** testa tusentals parameterkombinationer snabbt för att hitta idéer.
2. **Validering:** simulera en strategi realistiskt, med courtage, slippage, orderhantering och tidsordning, innan resultatet går att lita på.

En vektoriserad motor är snabb men förenklar handeln. En händelsestyrd motor är realistisk men långsam för stora parametersvep. Allt måste dessutom vara gratis och licensmässigt möjligt att bygga vidare på.

## Beslut

Vi bygger en **hybrid** med ett gemensamt strategi-API och två motorer:

- **Egen vektoriserad motor** (Python, Polars/NumPy, ev. Numba) för research och parametersvep, med kostnader påslagna som standard.
- **NautilusTrader** (LGPL-3.0, Rust-kärna med Python-API) för händelsestyrd validering av de strategier som ser lovande ut.

Resultaten från de två motorerna jämförs. En stor skillnad mellan dem är en varningssignal i sig.

## Alternativ som övervägdes

| Alternativ | Fördelar | Nackdelar | Varför inte valt |
|---|---|---|---|
| QuantConnect LEAN | Moget, många tillgångsslag, livehandel | Tungt (.NET, Docker), eget dataformat, lokal data rekommenderas från deras betalda marknad, svårt att integrera i ett eget gränssnitt | Omfattande konvertering av gratisdata och en tung miljö för ett projekt som utgår från dagsdata |
| vectorbt (open source) | Snabb, enkel | Gratisversionen underhålls bara, nyutveckling sker i den betalda PRO-versionen, licens med Commons Clause | Ingen långsiktig grund. PRO kostar pengar. |
| Bara egen motor | Full kontroll, enkel | Realistisk orderhantering är mycket arbete att bygga och verifiera | För stor risk för subtila fel i simuleringen |
| Bara NautilusTrader | Realistisk, en motor att underhålla | För långsam för stora parametersvep, högre tröskel för snabba idéer | Researchflödet blir för trögt |

## Konsekvenser

- **Positiva:** snabb research och trovärdig validering i samma verktyg. Båda motorerna är gratis och open source.
- **Negativa och risker:**
  - Två motorer att underhålla, och strategi-API:t måste fungera för båda.
  - NautilusTraders API är under aktiv utveckling (v2 är i release candidate-stadiet), så uppgraderingar kan kräva arbete.
- **Uppföljning:** pröva beslutet igen när Fas 4 är klar. Om skillnaden mellan motorerna är svår att förklara, eller om NautilusTraders API ändras kraftigt, tar vi ställning till om den egna motorn ska byggas ut i stället.
