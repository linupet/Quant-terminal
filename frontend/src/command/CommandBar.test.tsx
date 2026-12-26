import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { WorkspaceApi } from '../workspace/types'
import { WorkspaceContext } from '../workspace/WorkspaceContext'
import { CommandBar } from './CommandBar'
import { runCommand } from './runCommand'

const CTX = {
  tickers: ['NVDA', 'AMD', 'AMAT'],
  strategies: ['momentum', 'parhandel'],
  names: { NVDA: 'NVIDIA', AMD: 'Advanced Micro Devices', AMAT: 'Applied Materials' },
}

function setup() {
  const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({}, { status: 404 })),
  )
  render(
    <WorkspaceContext.Provider value={workspace}>
      <CommandBar context={CTX} />
      <textarea aria-label="annat fält" />
    </WorkspaceContext.Provider>,
  )
  return { workspace, input: screen.getByLabelText('Kommando'), user: userEvent.setup() }
}

beforeEach(() => {
  localStorage.clear()
})

describe('kommandofältet', () => {
  it('NVDA GO öppnar grafen och tömmer fältet', async () => {
    const { workspace, input, user } = setup()
    await user.type(input, 'nvda go{Enter}')
    expect(workspace.openPanel).toHaveBeenCalledWith('chart', { ticker: 'NVDA' })
    expect(input).toHaveValue('')
    expect(screen.getByRole('status', { name: '' })).toHaveTextContent('Graf NVDA')
  })

  it('ett okänt kommando ger ett meddelande och behåller texten', async () => {
    const { workspace, input, user } = setup()
    await user.type(input, 'XYZ GO{Enter}')
    expect(workspace.openPanel).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('Okänd ticker XYZ')
    expect(input).toHaveValue('XYZ GO')
  })

  it('förslag väljs med pilar och Enter', async () => {
    const { workspace, input, user } = setup()
    await user.type(input, 'am')
    const options = screen.getAllByRole('option')
    expect(options.map((o) => o.textContent)).toEqual([
      'AMD GOAdvanced Micro Devices',
      'AMAT GOApplied Materials',
    ])
    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')
    expect(workspace.openPanel).toHaveBeenCalledWith('chart', { ticker: 'AMAT' })
  })

  it('Tab fyller i förslaget, och ett kommando med argument väntar på resten', async () => {
    const { workspace, input, user } = setup()
    await user.type(input, 'B')
    await user.keyboard('{Tab}')
    expect(input).toHaveValue('BT ')
    await user.type(input, 'mom{Tab}{Enter}')
    expect(workspace.openPanel).toHaveBeenCalledWith('backtest', { strategy: 'momentum' })
  })

  it('klick på ett förslag utför det', async () => {
    const { workspace, input, user } = setup()
    await user.type(input, 'nv')
    await user.click(screen.getByRole('option', { name: /NVDA GO/ }))
    expect(workspace.openPanel).toHaveBeenCalledWith('chart', { ticker: 'NVDA' })
  })

  it('pil upp och ner bläddrar i historiken, som sparas', async () => {
    const { input, user } = setup()
    await user.type(input, 'RUNS{Enter}')
    await user.type(input, 'WATCH{Enter}')
    await user.keyboard('{ArrowUp}')
    expect(input).toHaveValue('WATCH')
    await user.keyboard('{ArrowUp}')
    expect(input).toHaveValue('RUNS')
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(input).toHaveValue('')
    expect(JSON.parse(localStorage.getItem('qt.commandHistory')!)).toEqual(['RUNS', 'WATCH'])
  })

  it('/ och Ctrl+K fokuserar fältet, men inte när man skriver i ett annat fält', async () => {
    const { input, user } = setup()
    const other = screen.getByLabelText('annat fält')
    await user.click(other)
    await user.keyboard('/')
    expect(other).toHaveFocus()
    expect(other).toHaveValue('/')
    await user.keyboard('{Control>}k{/Control}')
    expect(input).toHaveFocus()
    input.blur()
    await user.keyboard('/')
    expect(input).toHaveFocus()
    expect(input).toHaveValue('')
  })

  it('/ skrivs inte in när fältet redan har fokus efter ett kommando', async () => {
    const { input, user } = setup()
    await user.type(input, 'RUNS{Enter}')
    expect(input).toHaveFocus()
    await user.keyboard('/am')
    expect(input).toHaveValue('am')
  })

  it('Esc stänger förslagen och sedan fältet', async () => {
    const { input, user } = setup()
    await user.type(input, 'am')
    expect(screen.queryAllByRole('option')).toHaveLength(2)
    await user.keyboard('{Escape}')
    expect(screen.queryAllByRole('option')).toHaveLength(0)
    expect(input).toHaveValue('am')
    await user.keyboard('{Escape}')
    expect(input).toHaveValue('')
    expect(input).not.toHaveFocus()
  })

  it('LAYOUT RESET återställer layouten', async () => {
    const { workspace, input, user } = setup()
    await user.type(input, 'layout reset{Enter}')
    expect(workspace.resetLayout).toHaveBeenCalled()
  })
})

describe('kommandon till arbetsytan', () => {
  it.each([
    [{ kind: 'runs' } as const, ['runs']],
    [{ kind: 'run', id: 'x' } as const, ['run', { id: 'x' }]],
    [{ kind: 'watch' } as const, ['watchlist']],
    [{ kind: 'status' } as const, ['status']],
    [{ kind: 'lab' } as const, ['lab', {}]],
    [{ kind: 'backtest', strategy: 'momentum' } as const, ['backtest', { strategy: 'momentum' }]],
    [{ kind: 'help' } as const, ['help']],
  ])('%o', (command, call) => {
    const workspace: WorkspaceApi = { openPanel: vi.fn(), resetLayout: vi.fn() }
    runCommand(command, workspace)
    expect(workspace.openPanel).toHaveBeenCalledWith(...call)
  })
})
