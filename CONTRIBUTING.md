# Arbetssätt

Projektet byggs i steg med milstolpar och issues på GitHub. Varje ändring går genom en pull request med automatiska kontroller, precis som i en fond.

## Flödet för en uppgift

1. **Issue.** Varje uppgift har en issue med beskrivning och acceptanskriterier, kopplad till en milstolpe (Fas 0–5).
2. **Branch.** Namnet följer `issue-<nr>-<kort-namn>`, till exempel `issue-7-http-klient`. Branchen utgår alltid från senaste `main`.
3. **Commits.** Små och sammanhängande. Varje commit-meddelande slutar med issuenumret, se nedan.
4. **Lokalt.** `make check` ska vara grön innan push. Pre-commit stoppar formateringsfel, hemligheter och `.env`-filer redan vid commit.
5. **Pull request.** Följ PR-mallen. Första raden är `Closes #<nr>`. Det måste vara engelska "Closes", för GitHub förstår inte "Stänger".
6. **CI.** Tre jobb måste vara gröna: `make check` på Linux och macOS, och `docker compose` som bygger och testar hela miljön.
7. **Granskning.** Varje acceptanskriterium bockas av i PR:en med en beskrivning av hur det verifierats. Avvikelser från issuen förklaras.
8. **Merge.** Bara när allt är grönt. Merge-commit (`--no-ff`), så att varje uppgift syns som en enhet i historiken.

Historiken på `main` skrivs aldrig om.

## Commit-meddelanden

```
Kort sammanfattning i imperativ eller substantivform (#7)

- Vad som ändrats och varför, i punktform om det behövs
- Avvikelser eller beslut som en granskare behöver känna till
```

- Svenska, högst cirka 72 tecken på första raden
- Issuenumret i parentes sist på första raden
- Tillfälliga verifieringscommits (till exempel en avsiktligt röd CI-körning) märks `TILLFÄLLIG:` och tas bort innan merge

## Krav på kod

| Område | Krav |
|---|---|
| Python | `ruff` (formatering och linting), `mypy --strict`, varningar i tester räknas som fel |
| Frontend | Prettier, oxlint utan varningar, `tsc` strikt |
| Tester | Ny logik har tester. Tester gör aldrig nätverksanrop, extern data spelas in som fixtures. |
| Hemligheter | Bara i `.env`. Aldrig i kod, tester, loggar eller commit-meddelanden. |
| Beroenden | Licens kontrolleras automatiskt. Nya beroenden förs in i [KOSTNAD.md](KOSTNAD.md) i samma PR. |
| Datakällor | All utgående trafik går via den gemensamma HTTP-klienten med allowlist och budgetvakt |
| Strategier | Följer ADR-0004 och har ett test som kör `check_no_lookahead` (kontroll av framåtblickande) |

## Arkitekturbeslut (ADR)

Beslut som är svåra att ändra senare dokumenteras i [`docs/adr/`](docs/adr/) med [mallen](docs/adr/0000-mall.md). Ett beslut ändras aldrig i efterhand. Det ersätts av ett nytt ADR som hänvisar till det gamla.

Skriv ett ADR när du:
- väljer eller byter ett ramverk, en datakälla eller ett lagringsformat
- inför en princip som påverkar flera delar av systemet
- medvetet avviker från en tidigare princip

## Definition of done

En issue är klar när:
- [ ] alla acceptanskriterier är uppfyllda och verifierade i PR:en
- [ ] `make check` och CI är gröna
- [ ] dokumentation och KOSTNAD.md är uppdaterade
- [ ] eventuella nya arkitekturbeslut finns som ADR
