# ADR-0003: Versionerad datasjö i Parquet och DuckDB

- **Status:** Beslutat
- **Datum:** 2026-12-21
- **Issue:** #5

## Sammanhang

Backtester måste gå att återskapa exakt: samma kod och samma data ska alltid ge samma resultat. Gratisdata kan dessutom ändras i efterhand, till exempel när en källa rättar ett fel eller räknar om justeringar efter en split. Datamängden är liten, cirka 40 tickers × 25 år × 252 dagar ≈ 250 000 rader, och det mesta som görs med den är analytiska läsningar.

## Beslut

1. **Lagring i Parquet**, med DuckDB som frågemotor. Inga databasservrar behövs för prisdata.
2. **Ögonblicksbilder som aldrig ändras.** Varje synk skriver en ny version under `snapshot=<id>/`. En pekare anger senaste *godkända* version. En synk som inte klarar kvalitetskontrollerna blir aldrig den godkända versionen.
3. **Råpriser och justeringsfaktorer lagras separat.** Utdelningar och splitfaktorer sparas som de rapporterats. Justerade priser räknas fram när datan läses. Då går det alltid att se exakt vad som har justerats och varför.
4. **Varje backtest sparar vilken ögonblicksbild den använde** (körregistret i Fas 2), så att körningen kan återskapas.
5. **Postgres används för applikationsdata**, som körregister, innehav och användare, inte för prisdata.

## Alternativ som övervägdes

| Alternativ | Varför inte valt |
|---|---|
| Prisdata i Postgres/TimescaleDB | Fungerar, men analytiska läsningar är långsammare, och versionshantering av hela datamängder blir krångligare än med oföränderliga filer |
| Bara justerade priser (som de flesta källor levererar) | Justeringen blir en svart låda. Retroaktiva ändringar syns inte och kan inte granskas. |
| Skriva över data vid varje synk | Tidigare backtester kan inte återskapas |

## Konsekvenser

- **Positiva:**
  - Varje resultat går att återskapa.
  - Fel i källdata syns och kan granskas.
  - Snabba läsningar utan databasserver, och lätt att säkerhetskopiera, eftersom det bara är filer.
- **Negativa och risker:**
  - Ögonblicksbilderna tar diskutrymme. Det är försumbart i den här skalan, men en rensningspolicy för gamla, oanvända versioner kan behövas senare.
  - Justeringslogiken är vår egen och måste testas noga. Issue #10 kräver ett handräknat exempel med split och utdelning.
- **Uppföljning:** pröva lagringsformatet igen om intradagsdata läggs till, eftersom datamängden då växer med flera storleksordningar.
