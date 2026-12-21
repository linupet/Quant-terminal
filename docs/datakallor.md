# Datakällor och säker nätverkstrafik

All trafik mot externa datakällor går genom `quant_terminal.net.SafeHttpClient`. Ingen annan kod får göra egna HTTP-anrop mot omvärlden.

## Konfiguration

[`config/sources.toml`](../config/sources.toml) anger för varje källa:

| Fält | Betydelse |
|---|---|
| `hosts` | Värdar som källan får anropa (bara https) |
| `per_hour`, `per_day` | Källans gratisgränser, eller egna försiktiga gränser om källan inte publicerar några |
| `min_interval_seconds` | Minsta tid mellan två anrop (strypning) |
| `budget_fraction` | Andel av gränsen vi tillåter oss. Standard 0,8. |

Värdlistan ska stämma med KOSTNAD.md, och ett test kontrollerar det.

## Skydden

1. **Källans allowlist.** URL:en måste vara https och värden måste tillhöra källan. Annars avbryts anropet innan något händer, och budgeten belastas inte.
2. **Budgetvakt.** Varje anrop registreras i `data/state/budget.sqlite` *innan* det görs. Vid 80 % av gränsen, räknat i rullande fönster på 1 och 24 timmar, stoppas allt med `BudgetExceededError`.
   - Fönstren är strängare än källornas egna nollställningar vid hel timme eller midnatt.
   - Räkningen överlever omstarter och är säker när flera processer kör samtidigt. Det är testat med 20 samtidiga anrop mot en budget på 8: exakt 8 gick igenom.
3. **Transportspärr.** Varje förfrågan som faktiskt skickas kontrolleras igen mot alla tillåtna värdar. Omdirigeringar följs aldrig automatiskt.
4. **Omförsök** vid 429, 5xx och nätverksfel, med exponentiell backoff (1, 2, 4 sekunder och så vidare, högst 60) eller källans `Retry-After`. Varje omförsök räknas mot budgeten.
5. **Loggning** av varje anrop med källa, URL, status och tid. Parametrar som `token`, `key`, `secret` och liknande maskeras som `***`, och headers loggas aldrig.

## Budget för Tiingo

Gratisnivån är 50 anrop per timme och 1 000 per dygn. Vi tillåter oss **40 per timme och 800 per dygn**. Hela historiken för en ticker är ett anrop, så halvledaruniversumet (37 tickers) ryms inom en timmes budget.

## Lägga till en källa

1. Lägg till `[sources.<namn>]` i `config/sources.toml`.
2. Lägg till värdarna i KOSTNAD.md under "Godkända adresser", tillsammans med villkoren för källan.
3. Kör `make check`. Testet jämför värdlistorna.
