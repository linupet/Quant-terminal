import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'

afterEach(() => {
  vi.unstubAllGlobals()
})

const STATUS = {
  sync: null,
  current: null,
  budget: [{ source: 'tiingo', hour_used: 1, hour_budget: 40, day_used: 2, day_budget: 800 }],
}

/** Falsk backend som svarar per adress, som den riktiga. */
function fakeBackend(routes: Record<string, unknown>) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input).split('?')[0]!
    return path in routes
      ? Response.json(routes[path])
      : Response.json({ detail: 'saknas' }, { status: 404 })
  })
}

describe('App', () => {
  it('visar skalet med status från backend', async () => {
    vi.stubGlobal(
      'fetch',
      fakeBackend({ '/api/data/status': STATUS, '/api/backtests/strategies': [] }),
    )
    render(<App />)
    expect(screen.getByText('QUANT')).toBeInTheDocument()
    expect(await screen.findByText('Datasjön är tom')).toBeInTheDocument()
    expect(screen.getByText('1/40 h · 2/800 d')).toBeInTheDocument()
    expect(screen.getByLabelText('Kommando')).toBeInTheDocument()
  })

  it('tål oväntade svar från backend', async () => {
    // Universumet svarar med fel form: kommandofältet ska inte krascha.
    vi.stubGlobal(
      'fetch',
      fakeBackend({
        '/api/data/status': STATUS,
        '/api/data/universe/us_semiconductors': { oväntat: true },
      }),
    )
    render(<App />)
    expect(await screen.findByText('Datasjön är tom')).toBeInTheDocument()
  })

  it('säger tydligt till när backend inte svarar', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )
    render(<App />)
    expect(await screen.findByText(/BACKEND SVARAR INTE/)).toBeInTheDocument()
  })
})
