import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('visar skalet med status från backend', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json({
          sync: null,
          current: null,
          budget: [
            { source: 'tiingo', hour_used: 1, hour_budget: 40, day_used: 2, day_budget: 800 },
          ],
        }),
      ),
    )
    render(<App />)
    expect(screen.getByText('QUANT')).toBeInTheDocument()
    expect(await screen.findByText('Datasjön är tom')).toBeInTheDocument()
    expect(screen.getByText('1/40 h · 2/800 d')).toBeInTheDocument()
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
