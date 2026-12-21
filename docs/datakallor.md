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

## Tiingo-adaptern

`quant_terminal.data.tiingo.TiingoAdapter` hämtar dagspriser, en förfrågan per ticker.

- **Nyckeln** skickas som `Authorization: Token <nyckel>`, aldrig i URL:en, och läses från `TIINGO_API_KEY` i `.env`.
- **Råpriser** (open, high, low, close, volume), `divCash` och `splitFactor` sparas. Tiingos `adjClose` sparas bara för att kontrollera vår egen justering (ADR-0003).
- **Inkrementellt:** `start` sätts till dagen efter senast sparade dag. Utan `start` hämtas hela historiken.
- **Felhantering:**
  - en okänd eller avnoterad ticker ger `hittades inte`, och ett trasigt svar ger `ogiltigt svar`. Övriga tickers hämtas ändå.
  - en felaktig nyckel (401/403) stoppar direkt, så att budgeten inte bränns på resten
  - om budgeten tar slut avbryts hämtningen, och resten tas vid nästa körning

### Kontrollera din nyckel

Ett enda anrop som visar de senaste dagarna för SPY och hur mycket av budgeten som är förbrukad:

```bash
docker compose exec backend qt data check-tiingo
docker compose exec backend qt data check-tiingo --ticker NVDA
```

## Yahoo som kontrollkälla

`quant_terminal.data.yahoo.YahooControl` hämtar stängningskurser via yfinance och jämför dem med Tiingo. Yahoo används **aldrig som huvudkälla**, eftersom det saknar officiellt API.

- **Budget och strypning:** yfinance gör sina egna HTTP-anrop och kan inte gå genom `SafeHttpClient`. Budgeten för källan `yahoo` (160 per timme, 800 per dygn) reserveras därför före varje anrop, med minst 1 sekund mellan anropen. Vilka värdar som anropas styrs av yfinance (Yahoos egna domäner).
- **Splitjustering:** Yahoos `Close` är splitjusterad, medan Tiingos `close` är råpriset. Jämförelsen räknar om Tiingos råpriser till splitjusterad bas. Annars skulle varje dag före en split se ut som en avvikelse.
- **Fel hos Yahoo stoppar aldrig något.** Rate limit, avbrott och saknad data rapporteras som "ej tillgänglig".
- **Rapporten** innehåller en rad per avvikelse med ticker, datum, Tiingos värde, Yahoos värde och skillnaden i procent. Den visar också dagar som saknas hos den ena källan. Standardtoleransen är 0,5 %.
- Yahoos pågående handelsdag, efter Tiingos senaste dag, ignoreras.

### Jämför en ticker själv

Ett anrop mot vardera källan:

```bash
docker compose exec backend qt data compare --ticker NVDA
docker compose exec backend qt data compare --ticker NVDA --days 30 --tolerance 0.1
```

## Lägga till en källa

1. Lägg till `[sources.<namn>]` i `config/sources.toml`.
2. Lägg till värdarna i KOSTNAD.md under "Godkända adresser", tillsammans med villkoren för källan.
3. Kör `make check`. Testet jämför värdlistorna.
