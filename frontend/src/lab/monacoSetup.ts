// Monaco paketerad med appen. Bara editorns kärna, Python (färgning) och JSON (med schema)
// laddas, och laddaren pekas mot det lokala paketet i stället för sitt standard-CDN.
import { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/editor/editor.api'
import 'monaco-editor/languages/definitions/python/register'
import { jsonDefaults } from 'monaco-editor/languages/features/json/register'
import EditorWorker from 'monaco-editor/editor/editor.worker?worker'
import JsonWorker from 'monaco-editor/languages/features/json/json.worker?worker'

self.MonacoEnvironment = {
  getWorker: (_id: string, label: string) =>
    label === 'json' ? new JsonWorker() : new EditorWorker(),
}

loader.config({ monaco })

function cssVar(name: string, fallback: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

monaco.editor.defineTheme('quant', {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: 'keyword', foreground: 'ffb000' },
    { token: 'string', foreground: '3ddc84' },
    { token: 'number', foreground: '6cb6ff' },
    { token: 'comment', foreground: '7a7a7a', fontStyle: 'italic' },
  ],
  colors: {
    'editor.background': cssVar('--bg-panel', '#0a0a0a'),
    'editor.foreground': cssVar('--text', '#e6e6e6'),
    'editor.lineHighlightBackground': cssVar('--bg-raised', '#141414'),
    'editorLineNumber.foreground': '#4a4a4a',
    'editorCursor.foreground': cssVar('--amber', '#ffb000'),
    'editor.selectionBackground': '#ffb00040',
  },
})

export const editorFont = () => cssVar('--font-mono', 'monospace')

export { jsonDefaults, monaco }
