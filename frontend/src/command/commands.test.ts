import { describe, expect, it } from 'vitest'
import { parseCommand, suggest, type CommandContext } from './commands'
import { HISTORY_MAX, loadHistory, pushHistory, saveHistory } from './history'

const CTX: CommandContext = {
  tickers: ['NVDA', 'AMD', 'AMAT', 'ASML', 'SMH', 'SPY'],
  strategies: ['momentum', 'parhandel', 'relativ_styrka'],
}

function ok(input: string) {
  const r = parseCommand(input, CTX)
  if (!r.ok) throw new Error(`väntade ok för ${input}: ${r.error}`)
  return r.command
}

function err(input: string) {
  const r = parseCommand(input, CTX)
  if (r.ok) throw new Error(`väntade fel för ${input}`)
  return r.error
}

describe('tolken', () => {
  it.each([
    ['NVDA GO', { kind: 'chart', ticker: 'NVDA' }],
    ['nvda go', { kind: 'chart', ticker: 'NVDA' }],
    ['  amd   GO  ', { kind: 'chart', ticker: 'AMD' }],
    ['SMH', { kind: 'chart', ticker: 'SMH' }],
    ['BT momentum', { kind: 'backtest', strategy: 'momentum' }],
    ['bt MOMENTUM', { kind: 'backtest', strategy: 'momentum' }],
    ['BT', { kind: 'backtest' }],
    ['RUNS', { kind: 'runs' }],
    ['run 20261226t193306z-ed7db9', { kind: 'run', id: '20261226T193306Z-ed7db9' }],
    ['WATCH', { kind: 'watch' }],
    ['status', { kind: 'status' }],
    ['LAB', { kind: 'lab' }],
    ['LAB parhandel', { kind: 'lab', strategy: 'parhandel' }],
    ['LAYOUT RESET', { kind: 'layoutReset' }],
    ['layout reset', { kind: 'layoutReset' }],
    ['HELP', { kind: 'help' }],
    ['?', { kind: 'help' }],
  ])('%s', (input, command) => {
    expect(ok(input)).toEqual(command)
  })

  it.each([
    ['', 'Skriv ett kommando'],
    ['XYZ GO', 'Okänd ticker XYZ'],
    ['NVDA!! GO', 'inte en giltig ticker'],
    ['BT finnsinte', 'Okänd strategi finnsinte. Finns: momentum, parhandel, relativ_styrka'],
    ['BT momentum extra', 'BT tar en strategi'],
    ['RUN', 'Skriv RUN och körningens id'],
    ['RUN abc', 'Skriv RUN och körningens id'],
    ['LAYOUT', 'LAYOUT RESET'],
    ['RUNS nu', 'RUNS tar inga argument'],
    ['momentum', 'Menade du BT momentum?'],
    ['köp allt', 'Okänt kommando: köp allt. Skriv HELP'],
    ['XYZ', 'Okänt kommando'],
  ])('%s ger ett begripligt fel', (input, message) => {
    expect(err(input)).toContain(message)
  })
})

describe('förslagen', () => {
  it('tickers och kommandon efter prefix', () => {
    const values = suggest('am', CTX).map((s) => s.value)
    expect(values).toEqual(['AMD GO', 'AMAT GO'])
    expect(suggest('r', CTX).map((s) => s.label)).toEqual(['RUNS', 'RUN <id>', 'REPORT <id>'])
  })

  it('en exakt ticker kommer först', () => {
    const tickers = { ...CTX, tickers: ['AMDX', 'AMD'] }
    expect(suggest('AMD', tickers)[0]!.value).toBe('AMD GO')
  })

  it('strategier efter BT och LAB', () => {
    expect(suggest('BT p', CTX).map((s) => s.value)).toEqual(['BT parhandel'])
    expect(suggest('lab ', CTX)).toHaveLength(3)
  })

  it('kommandon med argument fylls i med mellanslag', () => {
    expect(suggest('B', CTX).find((s) => s.label === 'BT <strategi>')!.value).toBe('BT ')
  })

  it('namnet på bolaget visas', () => {
    expect(suggest('NV', CTX, { NVDA: 'NVIDIA' })[0]!.detail).toBe('NVIDIA')
  })

  it('inga förslag för tom text eller flera ord', () => {
    expect(suggest('', CTX)).toEqual([])
    expect(suggest('NVDA GO', CTX)).toEqual([])
  })

  it('högst åtta förslag', () => {
    const many = { ...CTX, tickers: Array.from({ length: 20 }, (_, i) => `A${i}`) }
    expect(suggest('A', many)).toHaveLength(8)
  })
})

describe('historiken', () => {
  function memory(initial?: string) {
    const data = new Map<string, string>(initial ? [['qt.commandHistory', initial]] : [])
    return {
      data,
      getItem: (k: string) => data.get(k) ?? null,
      setItem: (k: string, v: string) => void data.set(k, v),
    }
  }

  it('sparar och läser, utan dubbletter i rad', () => {
    const s = memory()
    let h = pushHistory([], 'NVDA GO')
    h = pushHistory(h, 'NVDA GO')
    h = pushHistory(h, 'RUNS')
    h = pushHistory(h, '   ')
    saveHistory(s, h)
    expect(loadHistory(s)).toEqual(['NVDA GO', 'RUNS'])
  })

  it('högst 50 kommandon', () => {
    let h: string[] = []
    for (let i = 0; i < 60; i++) h = pushHistory(h, `K${i}`)
    expect(h).toHaveLength(HISTORY_MAX)
    expect(h[0]).toBe('K10')
  })

  it('trasig historik ger tom lista', () => {
    expect(loadHistory(memory('{inte json'))).toEqual([])
    expect(loadHistory(memory('{"a": 1}'))).toEqual([])
    expect(loadHistory(memory('["ok", 3]'))).toEqual(['ok'])
    expect(loadHistory(undefined)).toEqual([])
  })
})
