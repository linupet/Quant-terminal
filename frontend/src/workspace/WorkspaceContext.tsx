import { createContext, useContext } from 'react'
import type { WorkspaceApi } from './types'

const noop: WorkspaceApi = {
  openPanel: () => {},
  resetLayout: () => {},
}

export const WorkspaceContext = createContext<WorkspaceApi>(noop)

/** Öppna paneler och återställ layouten, från vilken komponent som helst. */
export function useWorkspace(): WorkspaceApi {
  return useContext(WorkspaceContext)
}
