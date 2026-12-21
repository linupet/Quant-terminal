# Universum

Ett universum är listan över instrument som plattformen hämtar data för och testar strategier på. Varje universum är en TOML-fil i [`config/universes/`](../config/universes/). Att lägga till ett universum kräver bara en ny fil, ingen kod.

```bash
qt universe list                     # alla universum
qt universe show us_semiconductors   # bolag, referenser och källor
```

I Docker: `docker compose exec backend qt universe show us_semiconductors`.

## Filens uppbyggnad

```toml
name = "us_semiconductors"          # samma som filnamnet, gemener och _
description = "..."
currency = "USD"                     # än så länge bara USD
calendar = "XNYS"                    # börskalender för kontroll av handelsdagar

[[sources]]                          # varifrån medlemslistan kommer
etf = "SMH"
provider = "VanEck Semiconductor ETF, dagliga innehav"
url = "https://..."                  # måste vara https
as_of = 2026-12-16                   # datum för listan, inte i framtiden

[[members]]                          # ett block per bolag
ticker = "NVDA"
name = "NVIDIA Corporation"
in_etfs = ["SMH", "SOXX"]            # måste finnas bland [[sources]]

[[benchmarks]]                       # referenser att jämföra mot
ticker = "SMH"
name = "VanEck Semiconductor ETF"
role = "bransch"                     # bransch eller marknad
```

## Regler som kontrolleras

- Okända fält är fel. Det fångar stavfel som `tickr`.
- Tickers skrivs med versaler och siffror, med en eventuell klassändelse: `NVDA`, `BRK.B`.
- En ticker får bara förekomma en gång, bland bolag och referenser tillsammans.
- `in_etfs` måste hänvisa till en källa i `[[sources]]`.
- `as_of` får inte ligga i framtiden, och `url` måste vara https.
- `name` måste vara samma som filnamnet.

Fel visas med fil och position, till exempel:

```
Fel: config/universes/us_semiconductors.toml: universumet är ogiltigt:
  - members[7].ticker: ogiltig ticker 'mu': versaler och siffror, t.ex. NVDA eller BRK.B
```

Fel i enskilda fält visas först. Kontrollerna av dubbletter och källhänvisningar körs när fälten är korrekta.

## Lägga till ett universum

1. Kopiera en befintlig fil till `config/universes/<namn>.toml` och ändra `name`.
2. Fyll i källor, bolag och referenser.
3. Kör `qt universe show <namn>` och rätta eventuella fel.
4. Kör `make check`. Testet `test_alla_universum_i_repot_ar_giltiga` validerar alla filer automatiskt.

## Uppdatera ett universum

Fondernas innehav ändras över tid. Uppdatera listan och `as_of` för källan, och beskriv ändringen i PR:en.

Obs: universumet beskriver *dagens* sammansättning. Bolag som tidigare ingått men lämnat fonderna eller avnoterats saknas. Det ger överlevnadsbias i historiska tester, se [ADR-0002](adr/0002-datakallor-och-kostnad.md).
