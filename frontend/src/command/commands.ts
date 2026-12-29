// Kommandofältets tolk. Ren funktion utan beroenden, så att den går att testa utförligt.
//
// Syntax i Bloomberg-stil, gemener och versaler lika:
//   NVDA GO        graf för en ticker (GO kan utelämnas för kända tickers)
//   BT momentum    ny backtest för en strategi
//   RUNS, RUN <id>, REPORT <id>, WATCH, STATUS, LAB [strategi], WF [strategi], LAYOUT RESET, HELP

export type Command =
  | { kind: 'chart'; ticker: string }
  | { kind: 'backtest'; strategy?: string }
  | { kind: 'runs' }
  | { kind: 'run'; id: string }
  | { kind: 'report'; id: string }
  | { kind: 'watch' }
  | { kind: 'status' }
  | { kind: 'lab'; strategy?: string }
  | { kind: 'walkforward'; strategy?: string }
  | { kind: 'layoutReset' }
  | { kind: 'help' }

export type ParseResult = { ok: true; command: Command } | { ok: false; error: string }

export type CommandContext = {
  tickers: readonly string[]
  strategies: readonly string[]
}

export type CommandHelp = { syntax: string; description: string; example: string }

export const COMMANDS: readonly CommandHelp[] = [
  { syntax: '<TICKER> GO', description: 'Graf för en ticker', example: 'NVDA GO' },
  { syntax: 'BT <strategi>', description: 'Ny backtest', example: 'BT momentum' },
  { syntax: 'RUNS', description: 'Sparade körningar', example: 'RUNS' },
  {
    syntax: 'RUN <id>',
    description: 'En körning i detalj',
    example: 'RUN 20261226T193306Z-ed7db9',
  },
  {
    syntax: 'REPORT <id>',
    description: 'Resultatrapport: månader, drawdowns, affärer',
    example: 'REPORT 20261226T193306Z-ed7db9',
  },
  { syntax: 'WATCH', description: 'Bevakningslistan', example: 'WATCH' },
  { syntax: 'STATUS', description: 'Datasjön, kvalitet och budget', example: 'STATUS' },
  { syntax: 'LAB [strategi]', description: 'Strategilabb och svep', example: 'LAB momentum' },
  {
    syntax: 'WF [strategi]',
    description: 'Walk-forward: välj i träningen, pröva utanför',
    example: 'WF momentum',
  },
  { syntax: 'LAYOUT RESET', description: 'Återställ standardlayouten', example: 'LAYOUT RESET' },
  { syntax: 'HELP', description: 'Alla kommandon och kortkommandon', example: 'HELP' },
]

const RUN_ID = /^\d{8}T\d{6}Z-[0-9a-f]{6}$/i
const TICKER = /^[A-Z][A-Z0-9]{0,5}([.-][A-Z0-9]{1,2})?$/

function findStrategy(word: string, ctx: CommandContext): string | undefined {
  return ctx.strategies.find((s) => s.toLowerCase() === word.toLowerCase())
}

function strategyError(word: string, ctx: CommandContext): string {
  const list = ctx.strategies.join(', ') || 'inga'
  return `Okänd strategi ${word}. Finns: ${list}`
}

const KEYWORD = { backtest: 'BT', lab: 'LAB', walkforward: 'WF' } as const

function withStrategy(
  kind: 'backtest' | 'lab' | 'walkforward',
  rest: string[],
  ctx: CommandContext,
): ParseResult {
  if (rest.length === 0) return { ok: true, command: { kind } }
  if (rest.length > 1) return { ok: false, error: `${KEYWORD[kind]} tar en strategi` }
  const strategy = findStrategy(rest[0]!, ctx)
  return strategy
    ? { ok: true, command: { kind, strategy } }
    : { ok: false, error: strategyError(rest[0]!, ctx) }
}

function chart(word: string, ctx: CommandContext): ParseResult {
  const ticker = word.toUpperCase()
  if (!TICKER.test(ticker)) return { ok: false, error: `${word} är inte en giltig ticker` }
  if (!ctx.tickers.includes(ticker)) {
    return { ok: false, error: `Okänd ticker ${ticker} (finns inte i universumet)` }
  }
  return { ok: true, command: { kind: 'chart', ticker } }
}

export function parseCommand(input: string, ctx: CommandContext): ParseResult {
  const words = input.trim().split(/\s+/).filter(Boolean)
  if (words.length === 0) return { ok: false, error: 'Skriv ett kommando, till exempel NVDA GO' }
  const [first, ...rest] = words
  const head = first!.toUpperCase()
  const simple: Record<string, Command> = {
    RUNS: { kind: 'runs' },
    WATCH: { kind: 'watch' },
    STATUS: { kind: 'status' },
    HELP: { kind: 'help' },
    '?': { kind: 'help' },
  }
  if (head in simple) {
    return rest.length === 0
      ? { ok: true, command: simple[head]! }
      : { ok: false, error: `${head} tar inga argument` }
  }
  switch (head) {
    case 'BT':
      return withStrategy('backtest', rest, ctx)
    case 'LAB':
      return withStrategy('lab', rest, ctx)
    case 'WF':
      return withStrategy('walkforward', rest, ctx)
    case 'RUN':
    case 'REPORT':
    case 'RAPPORT': {
      const word = head === 'RUN' ? 'RUN' : head
      if (rest.length !== 1 || !RUN_ID.test(rest[0]!)) {
        return {
          ok: false,
          error: `Skriv ${word} och körningens id, till exempel ${word} 20261226T193306Z-ed7db9`,
        }
      }
      const id = rest[0]!.toLowerCase().replace(/^(\d{8})t(\d{6})z/, '$1T$2Z')
      return { ok: true, command: { kind: head === 'RUN' ? 'run' : 'report', id } }
    }
    case 'LAYOUT':
      return rest.length === 1 && rest[0]!.toUpperCase() === 'RESET'
        ? { ok: true, command: { kind: 'layoutReset' } }
        : { ok: false, error: 'Skriv LAYOUT RESET för att återställa standardlayouten' }
  }
  // <TICKER> GO, eller bara en känd ticker.
  if (rest.length === 1 && rest[0]!.toUpperCase() === 'GO') return chart(first!, ctx)
  if (rest.length === 0 && ctx.tickers.includes(head)) return chart(first!, ctx)
  if (rest.length === 0 && findStrategy(first!, ctx)) {
    return { ok: false, error: `Menade du BT ${findStrategy(first!, ctx)}?` }
  }
  return { ok: false, error: `Okänt kommando: ${input.trim()}. Skriv HELP för alla kommandon` }
}

export type Suggestion = { value: string; label: string; detail: string }

const MAX_SUGGESTIONS = 8

/** Förslag medan man skriver: kommandon, tickers och strategier. */
export function suggest(
  input: string,
  ctx: CommandContext,
  names: Readonly<Record<string, string>> = {},
): Suggestion[] {
  const text = input.trimStart()
  if (!text) return []
  const upper = text.toUpperCase()
  const words = upper.split(/\s+/)
  const out: Suggestion[] = []

  const details: Record<string, string> = {
    BT: 'Ny backtest',
    LAB: 'Strategilabb',
    WF: 'Walk-forward',
  }
  if (words.length === 2 && words[0]! in details) {
    for (const s of ctx.strategies) {
      if (s.toUpperCase().startsWith(words[1]!)) {
        out.push({
          value: `${words[0]} ${s}`,
          label: `${words[0]} ${s}`,
          detail: details[words[0]!]!,
        })
      }
    }
    return out.slice(0, MAX_SUGGESTIONS)
  }
  if (words.length > 1) return []

  const word = words[0]!
  for (const t of ctx.tickers) {
    if (t.startsWith(word))
      out.push({ value: `${t} GO`, label: `${t} GO`, detail: names[t] ?? 'Graf' })
  }
  for (const c of COMMANDS) {
    const keyword = c.syntax.split(' ')[0]!
    if (
      !keyword.startsWith('<') &&
      keyword.startsWith(word) &&
      !out.some((s) => s.value === c.example)
    ) {
      const value = c.syntax.includes('<') || c.syntax.includes('[') ? `${keyword} ` : c.syntax
      out.push({ value, label: c.syntax, detail: c.description })
    }
  }
  // En ticker som stämmer exakt kommer först, annars behålls ordningen.
  const exact = (x: Suggestion) => (x.value === `${word} GO` ? 1 : 0)
  out.sort((a, b) => exact(b) - exact(a))
  return out.slice(0, MAX_SUGGESTIONS)
}
