import { act, render, screen, waitFor } from '@testing-library/react'
import { useEffect } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'
import { LAYOUT_KEY } from './layout'
import { DockArea, WorkspaceProvider } from './Workspace'
import { useWorkspace } from './WorkspaceContext'
import type { WorkspaceApi } from './types'

const handle: { current?: WorkspaceApi } = {}

function Grab() {
  const api = useWorkspace()
  useEffect(() => {
    handle.current = api
  }, [api])
  return null
}

const workspace = {
  openPanel: (...args: Parameters<WorkspaceApi['openPanel']>) => handle.current!.openPanel(...args),
  resetLayout: () => handle.current!.resetLayout(),
}

function renderWorkspace() {
  return render(
    <WorkspaceProvider>
      <Grab />
      <div style={{ width: 1200, height: 800 }}>
        <DockArea />
      </div>
    </WorkspaceProvider>,
  )
}

function tabs(): string[] {
  return Array.from(document.querySelectorAll('.dv-tab')).map((t) => t.textContent?.trim() ?? '')
}

beforeEach(() => {
  localStorage.clear()
})

describe('arbetsytan', () => {
  it('visar standardlayouten första gången', async () => {
    renderWorkspace()
    await waitFor(() =>
      expect(tabs()).toEqual(
        expect.arrayContaining(['BEVAKNING', 'GRAF NVDA', 'KÖRNINGAR', 'DATASTATUS']),
      ),
    )
  })

  it('öppnar en ny panel, och fokuserar en som redan finns i stället för att dubblera', async () => {
    renderWorkspace()
    await waitFor(() => expect(tabs()).toContain('GRAF NVDA'))
    act(() => workspace.openPanel('chart', { ticker: 'AMD' }))
    act(() => workspace.openPanel('chart', { ticker: 'AMD' }))
    act(() => workspace.openPanel('chart', { ticker: 'NVDA' }))
    expect(tabs().filter((t) => t === 'GRAF AMD')).toHaveLength(1)
    expect(tabs().filter((t) => t === 'GRAF NVDA')).toHaveLength(1)
  })

  it('sparar layouten och återställer den vid nästa start', async () => {
    const { unmount } = renderWorkspace()
    await waitFor(() => expect(tabs()).toContain('GRAF NVDA'))
    act(() => workspace.openPanel('chart', { ticker: 'AMD' }))
    await waitFor(() => expect(localStorage.getItem(LAYOUT_KEY)).toContain('chart:AMD'), {
      timeout: 2000,
    })
    unmount()
    renderWorkspace()
    await waitFor(() => expect(tabs()).toContain('GRAF AMD'))
  })

  it('kastar en trasig layout och visar standardlayouten', async () => {
    localStorage.setItem(
      LAYOUT_KEY,
      JSON.stringify({
        version: 1,
        layout: { grid: { x: 1 }, panels: { a: { id: 'a', contentComponent: 'finnsinte' } } },
      }),
    )
    renderWorkspace()
    await waitFor(() => expect(tabs()).toContain('BEVAKNING'))
    expect(screen.queryByText('finnsinte')).not.toBeInTheDocument()
  })

  it('återställer standardlayouten', async () => {
    renderWorkspace()
    await waitFor(() => expect(tabs()).toContain('GRAF NVDA'))
    act(() => workspace.openPanel('chart', { ticker: 'AMD' }))
    act(() => workspace.resetLayout())
    expect(tabs()).not.toContain('GRAF AMD')
    expect(tabs()).toContain('BEVAKNING')
  })
})
