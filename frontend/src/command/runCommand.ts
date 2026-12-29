import type { WorkspaceApi } from '../workspace/types'
import type { Command } from './commands'

/** Utför ett tolkat kommando i arbetsytan. */
export function runCommand(command: Command, workspace: WorkspaceApi): string {
  switch (command.kind) {
    case 'chart':
      workspace.openPanel('chart', { ticker: command.ticker })
      return `Graf ${command.ticker}`
    case 'backtest':
      workspace.openPanel('backtest', command.strategy ? { strategy: command.strategy } : {})
      return command.strategy ? `Ny backtest: ${command.strategy}` : 'Ny backtest'
    case 'runs':
      workspace.openPanel('runs')
      return 'Körningar'
    case 'run':
      workspace.openPanel('run', { id: command.id })
      return `Körning ${command.id}`
    case 'report':
      workspace.openPanel('report', { id: command.id })
      return `Rapport ${command.id}`
    case 'watch':
      workspace.openPanel('watchlist')
      return 'Bevakning'
    case 'status':
      workspace.openPanel('status')
      return 'Datastatus'
    case 'lab':
      workspace.openPanel('lab', command.strategy ? { strategy: command.strategy } : {})
      return 'Strategilabb'
    case 'walkforward':
      workspace.openPanel('walkforward', command.strategy ? { strategy: command.strategy } : {})
      return 'Walk-forward'
    case 'layoutReset':
      workspace.resetLayout()
      return 'Standardlayouten är återställd'
    case 'help':
      workspace.openPanel('help')
      return 'Hjälp'
  }
}
