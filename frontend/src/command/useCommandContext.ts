import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { CommandContext } from './commands'

export const DEFAULT_UNIVERSE = 'us_semiconductors'

export type CommandData = CommandContext & { names: Record<string, string> }

const EMPTY: CommandData = { tickers: [], strategies: [], names: {} }

let cached: Promise<CommandData> | null = null

async function fetchCommandData(): Promise<CommandData> {
  const [universe, strategies] = await Promise.allSettled([
    api.universe(DEFAULT_UNIVERSE),
    api.strategies(),
  ])
  const names: Record<string, string> = {}
  const tickers: string[] = []
  // Tål oväntade svar: då blir listorna tomma i stället för att terminalen kraschar.
  if (universe.status === 'fulfilled') {
    const { members, benchmarks } = universe.value
    const all = [
      ...(Array.isArray(members) ? members : []),
      ...(Array.isArray(benchmarks) ? benchmarks : []),
    ]
    for (const m of all) {
      tickers.push(m.ticker)
      names[m.ticker] = m.name
    }
  }
  const list =
    strategies.status === 'fulfilled' && Array.isArray(strategies.value) ? strategies.value : []
  const data = { tickers, names, strategies: list.map((s) => s.name) }
  // Ett misslyckat försök cachas inte, så att nästa panel försöker igen.
  if (tickers.length === 0 || list.length === 0) cached = null
  return data
}

/** Universum och strategier, hämtade en gång och delade av alla paneler. */
export function loadCommandData(): Promise<CommandData> {
  cached ??= fetchCommandData()
  return cached
}

/** Endast för tester. */
export function resetCommandDataCache(): void {
  cached = null
}

/** Tickers (med namn) och strategier för tolken, förslagen och panelerna. */
export function useCommandContext(): CommandData {
  const [data, setData] = useState<CommandData>(EMPTY)
  useEffect(() => {
    let alive = true
    void loadCommandData().then((d) => {
      if (alive) setData(d)
    })
    return () => {
      alive = false
    }
  }, [])
  return data
}
