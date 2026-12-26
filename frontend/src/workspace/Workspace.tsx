import 'dockview-react/dist/styles/dockview.css'
import '../styles/dockview-theme.css'
import {
  DockviewReact,
  type DockviewApi,
  type DockviewReadyEvent,
  type DockviewTheme,
} from 'dockview-react'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from 'react'
import { browserStorage, clearLayout, loadLayout, saveLayout } from './layout'
import { addPanel, buildDefaultLayout } from './defaultLayout'
import { dockviewComponents, PANELS } from './registry'
import { panelId, type PanelParams, type WorkspaceApi } from './types'
import { WorkspaceContext } from './WorkspaceContext'

const THEME: DockviewTheme = {
  name: 'quant',
  className: 'dockview-theme-dark qt-dockview',
  colorScheme: 'dark',
}

const SAVE_DELAY_MS = 300

// Kopplingen mellan providern (som delar ut API:t) och panelytan (som äger Dockview).
const AttachContext = createContext<(api: DockviewApi) => void>(() => {})

/** Delar ut arbetsytans API (öppna paneler, återställ layout) till hela terminalen. */
export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const apiRef = useRef<DockviewApi | null>(null)
  const attach = useCallback((api: DockviewApi) => {
    apiRef.current = api
  }, [])
  const workspaceApi = useMemo<WorkspaceApi>(
    () => ({
      openPanel: (kind, params) => {
        const api = apiRef.current
        if (!api) return
        const p = (params ?? {}) as PanelParams[typeof kind]
        const existing = api.getPanel(panelId(kind, p))
        if (existing) {
          existing.api.updateParameters(p)
          existing.api.setTitle(PANELS[kind].title(p))
          existing.api.setActive()
          return
        }
        addPanel(api, kind, p)
      },
      resetLayout: () => {
        const api = apiRef.current
        if (!api) return
        clearLayout(browserStorage())
        buildDefaultLayout(api)
      },
    }),
    [],
  )
  return (
    <AttachContext.Provider value={attach}>
      <WorkspaceContext.Provider value={workspaceApi}>{children}</WorkspaceContext.Provider>
    </AttachContext.Provider>
  )
}

/** Panelytan med Dockview. Layouten sparas lokalt i webbläsaren och återställs vid start. */
export function DockArea() {
  const attach = useContext(AttachContext)
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const onReady = useCallback(
    (event: DockviewReadyEvent) => {
      const api = event.api
      attach(api)
      const storage = browserStorage()
      const saved = loadLayout(storage)
      let restored = false
      if (saved) {
        try {
          api.fromJSON(saved as Parameters<DockviewApi['fromJSON']>[0])
          restored = api.panels.length > 0
        } catch (e) {
          console.warn('Sparad layout kunde inte läsas och kastades', e)
        }
      }
      if (!restored) {
        clearLayout(storage)
        buildDefaultLayout(api)
      }
      api.onDidLayoutChange(() => {
        clearTimeout(saveTimer.current)
        saveTimer.current = setTimeout(() => saveLayout(storage, api.toJSON()), SAVE_DELAY_MS)
      })
    },
    [attach],
  )

  useEffect(() => () => clearTimeout(saveTimer.current), [])

  return (
    <div className="dock-host" data-testid="workspace">
      <DockviewReact
        components={dockviewComponents}
        onReady={onReady}
        theme={THEME}
        disableFloatingGroups
      />
    </div>
  )
}
