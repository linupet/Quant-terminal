import { useEffect, useMemo, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { PricesOut } from '../api/schema'
import { PriceChart } from '../charts/PriceChart'
import { chartColors } from '../charts/theme'
import {
  PERIODS,
  periodStart,
  summarize,
  toCandles,
  toVolume,
  type Period,
} from '../charts/convert'
import { useCommandContext } from '../command/useCommandContext'
import { formatNumber, formatPercent, signClass } from '../lib/format'

type Load =
  { state: 'loading' } | { state: 'error'; message: string } | { state: 'done'; prices: PricesOut }

type Result = { key: string; load: Load }

/** Graf för en ticker: candlesticks, volym, period och justerade eller ojusterade priser. */
export function ChartPanel({ ticker, today }: { ticker: string; today?: Date }) {
  const [period, setPeriod] = useState<Period>('1Y')
  const [adjusted, setAdjusted] = useState(true)
  const [now] = useState(() => today ?? new Date())
  const [result, setResult] = useState<Result>({ key: '', load: { state: 'loading' } })
  const { names } = useCommandContext()
  const start = periodStart(period, now)
  const key = `${ticker}|${start ?? 'max'}|${adjusted}`
  // Ett svar för en tidigare period eller ticker visas inte: då laddas den nya.
  const load: Load = result.key === key ? result.load : { state: 'loading' }

  useEffect(() => {
    let alive = true
    api
      .prices({ tickers: [ticker], start, adjusted })
      .then((prices) => alive && setResult({ key, load: { state: 'done', prices } }))
      .catch((e: unknown) => {
        if (!alive) return
        const message =
          e instanceof ApiError && e.status === 404
            ? e.message
            : `Kunde inte hämta priser: ${e instanceof Error ? e.message : String(e)}`
        setResult({ key, load: { state: 'error', message } })
      })
    return () => {
      alive = false
    }
  }, [ticker, start, adjusted, key])

  const series = load.state === 'done' ? load.prices.series[ticker] : undefined
  const { candles, volume } = useMemo(() => {
    if (!series) return { candles: [], volume: [] }
    const c = chartColors()
    return { candles: toCandles(series), volume: toVolume(series, c.up, c.down) }
  }, [series])
  const summary = summarize(candles)

  return (
    <div className="chart-panel">
      <div className="chart-toolbar">
        <span className="amber chart-ticker">{ticker}</span>
        <span className="muted chart-name">{names[ticker] ?? ''}</span>
        {summary && (
          <>
            <span>{formatNumber(summary.last)}</span>
            <span className={signClass(summary.change)}>
              {formatPercent(summary.change, 2, true)}
            </span>
            <span className="muted">
              {period}{' '}
              <span className={signClass(summary.periodReturn)}>
                {formatPercent(summary.periodReturn, 1, true)}
              </span>
            </span>
            <span className="muted">t.o.m. {summary.lastDay}</span>
          </>
        )}
        <span className="status-spacer" />
        <div className="segmented" role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <button key={p} type="button" aria-pressed={p === period} onClick={() => setPeriod(p)}>
              {p}
            </button>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="Priser">
          <button
            type="button"
            aria-pressed={adjusted}
            onClick={() => setAdjusted(true)}
            title="Justerat för splittar och utdelningar"
          >
            JUST
          </button>
          <button
            type="button"
            aria-pressed={!adjusted}
            onClick={() => setAdjusted(false)}
            title="Priserna som de var den dagen"
          >
            RÅ
          </button>
        </div>
      </div>
      <div className="chart-area">
        {load.state === 'error' && (
          <div className="notice notice-error" role="alert">
            <p>{load.message}</p>
          </div>
        )}
        {load.state === 'done' && !series && (
          <div className="notice" role="status">
            <p>Ingen data för {ticker} i datasjön.</p>
          </div>
        )}
        {load.state === 'done' && series && candles.length === 0 && (
          <div className="notice" role="status">
            <p>
              Inga handelsdagar för {ticker} under perioden {period}.
            </p>
          </div>
        )}
        <PriceChart candles={candles} volume={volume} />
      </div>
    </div>
  )
}
