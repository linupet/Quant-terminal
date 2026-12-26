import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { CommandContext } from './commands'

export const DEFAULT_UNIVERSE = 'us_semiconductors'

export type CommandData = CommandContext & { names: Record<string, string> }

const EMPTY: CommandData = { tickers: [], strategies: [], names: {} }

/** Tickers (med namn) och strategier för tolken och förslagen. Hämtas en gång. */
export function useCommandContext(): CommandData {
  const [data, setData] = useState<CommandData>(EMPTY)
  useEffect(() => {
    let alive = true
    void Promise.allSettled([api.universe(DEFAULT_UNIVERSE), api.strategies()]).then(
      ([universe, strategies]) => {
        if (!alive) return
        const names: Record<string, string> = {}
        const tickers: string[] = []
        // Tål oväntade svar: då blir listorna tomma i stället för att terminalen kraschar.
        if (universe.status === 'fulfilled') {
          const { members, benchmarks } = universe.value
          for (const m of [
            ...(Array.isArray(members) ? members : []),
            ...(Array.isArray(benchmarks) ? benchmarks : []),
          ]) {
            tickers.push(m.ticker)
            names[m.ticker] = m.name
          }
        }
        const list =
          strategies.status === 'fulfilled' && Array.isArray(strategies.value)
            ? strategies.value
            : []
        setData({ tickers, names, strategies: list.map((s) => s.name) })
      },
    )
    return () => {
      alive = false
    }
  }, [])
  return data
}
