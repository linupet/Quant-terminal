# ADR-0002: Datakällor och kostnadsprinciper

- **Status:** Beslutat
- **Datum:** 2026-12-21
- **Issue:** #5

## Sammanhang

Ett grundkrav är att **ingenting får kosta pengar**. Samtidigt ska datan hålla en kvalitet som går att bygga seriösa tester på. Första versionen avgränsas till **amerikanska halvledaraktier** (beståndsdelar i SMH och SOXX) med referenserna SMH, SOXX, SPY och QQQ, och till **daglig OHLCV-data**.

Projektet är privat och för personligt bruk. Det påverkar vilka licensvillkor som gäller.

## Beslut

**Datakällor:**

| Roll | Källa | Motivering |
|---|---|---|
| Huvudkälla, priser | Tiingo, gratiskonto utan kort | Riktigt API med nyckel och dokumenterade gränser (50 anrop/timme, 1 000/dygn). Historik tillbaka till 1962. Råpriser plus utdelningar och splitfaktorer. Hela historiken för en ticker räknas som ett anrop. |
| Kontroll, priser | yfinance | Oberoende jämförelse som fångar fel i splitjusteringar. Används aldrig som huvudkälla, eftersom det inte finns något officiellt API och tjänsten är instabil. |
| Fundamenta (senare) | SEC EDGAR (data.sec.gov) | Offentlig data, ingen nyckel, bulkfiler varje natt |
| Makro (senare) | FRED | Gratis nyckel, offentlig data |

**Kostnadsprinciper:**

1. Ingen betalmetod registreras hos någon tjänst.
2. Allt körs lokalt, utan molntjänster.
3. All utgående trafik går via en klient med allowlist av värdar.
4. En budgetvakt per källa stoppar vid 80 % av gratisgränsen.
5. Licensen för varje beroende kontrolleras automatiskt i CI (`make licenses`). Kända betalpaket är svartlistade.
6. Alla externa beroenden dokumenteras i [KOSTNAD.md](../../KOSTNAD.md).

## Alternativ som övervägdes

| Alternativ | Varför inte valt |
|---|---|
| yfinance som huvudkälla | Inget officiellt API. Odokumenterade gränser och tillfälliga IP-blockeringar. Gick sönder efter Yahoos omgörning 2025. |
| Stooq | Kräver sedan början av 2026 en API-nyckel som hämtas via CAPTCHA, och har haft avbrott |
| Alpha Vantage, gratisnivå | 25 anrop per dygn räcker inte ens för universumet |
| Betaldata (EODHD, Polygon, Börsdata) | Bryter mot kostnadskravet |
| Nordiska aktier | Tydligt sämre gratisdata. Inga gratis fundamenta motsvarande SEC. |

## Konsekvenser

- **Positiva:** gratis, med en dokumenterad och kontrollerbar datakvalitet. Kontrollkällan fångar de vanligaste felen.
- **Negativa och risker:**
  - **Överlevnadsbias.** Universumet utgår från dagens bolag, och avnoterade bolag saknas. Plattformen ska visa detta öppet, och i Fas 1 används SIC-koder från SEC för att visa vilka bolag som saknas.
  - **Licensvillkor.** Tiingos gratisnivå och Yahoos villkor gäller icke-kommersiellt eller personligt bruk. Detsamma gäller Docker Desktop, som är gratis för personligt bruk.
- **Uppföljning:**
  - Om projektet någon gång ska användas i en organisation måste villkoren för Tiingo, Yahoo och Docker Desktop ses över först (se KOSTNAD.md).
  - Datakällorna är utbytbara adaptrar, så en källa kan bytas utan att resten av systemet ändras.
