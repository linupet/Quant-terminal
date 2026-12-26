# Data-API

Backendens API nås genom nginx på **http://localhost:8080** och bara från den egna datorn. Den interaktiva dokumentationen, där du kan prova anropen, finns på **http://localhost:8080/api/docs** när miljön är igång.

| Endpoint | Svar |
|---|---|
| `GET /api/data/status` | Senaste synk, gällande version (med kvalitet) och budget för alla datakällor |
| `GET /api/data/universe/{namn}` | Bolag, referenser och källor, t.ex. `us_semiconductors` |
| `GET /api/data/snapshots` | Alla versioner, nyast först, med markering av den gällande och dess kvalitet |
| `GET /api/data/quality/{snapshot}` | Sparad kvalitetsrapport för en version |
| `GET /api/data/prices?tickers=NVDA,AMD&start=&end=&adjusted=&snapshot=` | Dagspriser kolumnvis per ticker |

## Priser

- **`tickers`**: kommaseparerade, högst 50. Gemener blir versaler, och dubbletter tas bort.
- **`adjusted`**: standard `true`. Då är priserna justerade för splittar och utdelningar, och volymen för splittar, relativt versionens sista dag. Med `false` blir det råpriser.
- **`snapshot`**: en exakt version. Standard är senaste godkända. Samma version ger alltid samma svar.
- **Svaret** har formen `{snapshot, adjusted, series: {TICKER: {day, open, high, low, close, volume}}, missing}`. Tickers som inte finns i versionen listas i `missing`. Värden som inte är ändliga blir `null`.

Exempel:

```bash
curl 'http://localhost:8080/api/data/prices?tickers=NVDA&start=2026-12-01'
```

## Säkerhet

- **Validering:** snapshot-id och universumnamn kontrolleras mot strikta mönster innan de används i en filsökväg, så att sökvägsmanipulation avvisas. Tickers valideras också.
- **Bara lokalt:** API:t har ingen inloggning än (en användare, bundet till 127.0.0.1). Datamodellen förbereds för flera användare i Fas 5.

### Skydd mot andra webbsidor (#54)

Att porten bara nås från den egna datorn räcker inte. En vanlig webbsida i samma webbläsare kan skicka anrop till `localhost`. Mellanlagret i `backend/src/quant_terminal/api/security.py` stänger de vägarna:

| Kontroll | Gäller | Skyddar mot | Svar |
|---|---|---|---|
| **Host** måste vara `localhost`, `127.0.0.1`, `::1` eller `backend` | alla anrop och WebSocket | DNS-rebinding, där en främmande domän pekas om till 127.0.0.1 | `403` |
| **Origin** måste vara samma ursprung som terminalen, och `Sec-Fetch-Site: cross-site` nekas | POST, PUT, PATCH, DELETE och WebSocket | att en annan sida startar körningar eller öppnar en WebSocket | `403` (WebSocket stängs med kod 1008) |
| **Content-Type** måste vara `application/json` | POST, PUT, PATCH | formulär och text, som andra sidor kan skicka utan förhandsfråga | `415` |

- Läsning (GET) kräver ingen Origin. En annan sida kan skicka anropet, men inte läsa svaret, eftersom API:t inte skickar några CORS-rubriker.
- Anrop utan Origin godkänns, eftersom webbläsare alltid skickar Origin för ändrande anrop och WebSocket. `curl`, `qt`-kommandona och testerna fungerar därför som förut.
- Fler värdnamn kan läggas till med `ALLOWED_HOSTS` i `.env`, som en JSON-lista, till exempel `ALLOWED_HOSTS='["localhost","127.0.0.1","::1","backend","terminal.lan"]'`.
- nginx skickar vidare webbläsarens Host med porten (`$http_host`), så att den kan jämföras med Origin.

## TypeScript-typer för frontend

Frontendens typer genereras från API:ets OpenAPI-schema, så att frontend och backend inte kan glida isär:

```bash
make api-types         # skriver frontend/src/api/openapi.json och frontend/src/api/schema.ts
make api-types-check   # ingår i make check och CI, och stoppar om typerna är inaktuella
```

Den typade klienten finns i `frontend/src/api/client.ts`:

```ts
import { api } from './api/client'
const { series } = await api.prices({ tickers: ['NVDA', 'AMD'], start: '2026-01-01' })
```

Generatorn (`quant_terminal.tooling.ts_types`) är egen kod. `openapi-typescript` fungerar inte med TypeScript 7, och en egen generator ger dessutom ett beroende mindre.

## Backtester

Endpoints under `/api/backtests` beskrivs i [Backtester](backtest.md#api).
