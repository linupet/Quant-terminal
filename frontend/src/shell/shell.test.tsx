import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { StatusOut } from '../api/schema'
import { usePolling } from '../lib/usePolling'
import { Clock } from './Clock'
import { ErrorBoundary } from './ErrorBoundary'
import { StatusBarView } from './StatusBar'

const STATUS: StatusOut = {
  current: {
    id: '20261226T153102Z-085715',
    created_at: '2026-12-26T15:31:02Z',
    rows: 259009,
    tickers: ['NVDA'],
    first_day: '1972-06-01',
    last_day: '2026-12-24',
    current: true,
    quality: 'gul',
  },
  sync: {
    started_at: '2026-12-26T02:00:00Z',
    finished_at: '2026-12-26T02:01:30Z',
    mode: 'incremental',
    universe: 'us_semiconductors',
    message: 'ok',
    quality: 'gul',
    new_rows: 37,
    approved: true,
    snapshot: '20261226T153102Z-085715',
    failures: {},
    stopped_reason: '',
  },
  budget: [
    { source: 'tiingo', hour_used: 31, hour_budget: 40, day_used: 40, day_budget: 800 },
    { source: 'yahoo', hour_used: 0, hour_budget: 160, day_used: 0, day_budget: 1000 },
    { source: 'fred', hour_used: 0, hour_budget: 2400, day_used: 0, day_budget: 16000 },
  ],
}

describe('statusraden', () => {
  it('visar version, kvalitet, synk i svensk tid och budget', () => {
    render(<StatusBarView status={STATUS} />)
    expect(screen.getByText('1226-1531 · t.o.m. 2026-12-24')).toBeInTheDocument()
    expect(screen.getByText('GUL')).toHaveClass('status-warn')
    expect(screen.getByText('2026-12-26 03:01')).toBeInTheDocument()
    expect(screen.getByText('31/40 h · 40/800 d')).toHaveClass('status-warn') // över 75 %
    expect(screen.getByText('0/160 h · 0/1000 d')).not.toHaveClass('status-warn')
    expect(screen.getByText('API OK')).toBeInTheDocument()
    expect(screen.queryByText('FRED')).not.toBeInTheDocument() // oanvänd källa döljs
  })

  it('markerar en synk som inte godkändes', () => {
    render(<StatusBarView status={{ ...STATUS, sync: { ...STATUS.sync!, approved: false } }} />)
    expect(screen.getByText(/ej godkänd/)).toHaveClass('status-warn')
  })

  it('behåller senaste status men varnar när backend slutar svara', () => {
    render(<StatusBarView status={STATUS} error={new Error('HTTP 502')} />)
    expect(screen.getByText('GUL')).toBeInTheDocument()
    expect(screen.getByText('BACKEND SVARAR INTE')).toHaveClass('status-error')
  })

  it('visar att status hämtas', () => {
    render(<StatusBarView />)
    expect(screen.getByText('Hämtar status …')).toBeInTheDocument()
  })
})

describe('klockan', () => {
  it('visar svensk tid och New York-tid', () => {
    render(<Clock now={new Date('2026-12-26T19:30:00Z')} />)
    expect(screen.getByLabelText('Klocka')).toHaveTextContent('STO 20:30 · NY 14:30')
  })
})

describe('felgränsen', () => {
  function Broken(): never {
    throw new Error('trasig panel')
  }

  it('visar felet och låter resten fungera', async () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    render(
      <>
        <ErrorBoundary title="Grafen">
          <Broken />
        </ErrorBoundary>
        <p>resten</p>
      </>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Grafentrasig panel')
    expect(screen.getByText('resten')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Försök igen'))
    expect(screen.getByRole('alert')).toBeInTheDocument() // kastar igen
    spy.mockRestore()
  })
})

describe('usePolling', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  function Probe({ fetcher }: { fetcher: () => Promise<number> }) {
    const { data, error } = usePolling(fetcher, 1000)
    return (
      <p>
        {data ?? 'ingen'} {error?.message ?? ''}
      </p>
    )
  }

  it('hämtar direkt och sedan med intervall, och behåller data vid fel', async () => {
    vi.useFakeTimers()
    let n = 0
    const fetcher = vi.fn(async () => {
      n += 1
      if (n === 3) throw new Error('nere')
      return n
    })
    render(<Probe fetcher={fetcher} />)
    await act(async () => {})
    expect(screen.getByText(/^1/)).toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(screen.getByText(/^2/)).toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(screen.getByText('2 nere')).toBeInTheDocument()
  })
})
