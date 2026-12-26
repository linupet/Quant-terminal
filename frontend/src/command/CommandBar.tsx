import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { browserStorage } from '../workspace/layout'
import { useWorkspace } from '../workspace/WorkspaceContext'
import { parseCommand, suggest, type CommandContext } from './commands'
import { loadHistory, pushHistory, saveHistory } from './history'
import { runCommand } from './runCommand'
import { useCommandContext } from './useCommandContext'

/** Är fokus i ett fält där man skriver? Då ska / och Ctrl+K inte fånga tangenten. */
function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)
}

type Props = { context?: CommandContext & { names?: Record<string, string> } }

/** Kommandofältet i toppfältet. `/` eller Ctrl+K fokuserar, Esc lämnar. */
export function CommandBar({ context }: Props) {
  const loaded = useCommandContext()
  const ctx = context ?? loaded
  const names = context?.names ?? loaded.names
  const workspace = useWorkspace()
  const inputRef = useRef<HTMLInputElement>(null)
  const listId = useId()
  const [text, setText] = useState('')
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null)
  const [history, setHistory] = useState(() => loadHistory(browserStorage()))
  const [historyPos, setHistoryPos] = useState<number | null>(null)
  const [selected, setSelected] = useState(-1)
  const [open, setOpen] = useState(false)
  const blurTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(blurTimer.current), [])

  const suggestions = useMemo(
    () => (open ? suggest(text, ctx, names) : []),
    [open, text, ctx, names],
  )

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      const ctrlK = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k'
      if (ctrlK || (e.key === '/' && !isTyping(e.target))) {
        e.preventDefault()
        inputRef.current?.focus()
        inputRef.current?.select()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function execute(input: string) {
    const result = parseCommand(input, ctx)
    if (!result.ok) {
      setMessage({ text: result.error, error: true })
      return
    }
    const next = pushHistory(history, input)
    setHistory(next)
    saveHistory(browserStorage(), next)
    setMessage({ text: runCommand(result.command, workspace), error: false })
    setText('')
    setHistoryPos(null)
    setOpen(false)
    setSelected(-1)
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === '/' && text === '') {
      e.preventDefault() // fältet har redan fokus: / ska inte skrivas in
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const choice = selected >= 0 ? suggestions[selected] : undefined
      if (choice && choice.value.endsWith(' ')) {
        setText(choice.value)
        setSelected(-1)
      } else {
        execute(choice?.value ?? text)
      }
    } else if (e.key === 'Escape') {
      if (open && suggestions.length) {
        setOpen(false)
      } else {
        setText('')
        setMessage(null)
        inputRef.current?.blur()
      }
    } else if (e.key === 'Tab' && suggestions.length) {
      e.preventDefault()
      setText(suggestions[Math.max(selected, 0)]!.value)
      setSelected(-1)
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const down = e.key === 'ArrowDown'
      if (suggestions.length) {
        const n = suggestions.length
        setSelected((s) => (down ? (s + 1) % n : (s - 1 + n) % n))
      } else if (history.length) {
        // Historik: upp går bakåt, ner framåt.
        const pos = historyPos ?? history.length
        const next = down ? Math.min(pos + 1, history.length) : Math.max(pos - 1, 0)
        setHistoryPos(next === history.length ? null : next)
        setText(next === history.length ? '' : history[next]!)
      }
    }
  }

  return (
    <div className="command">
      <span className="command-prompt" aria-hidden>
        &gt;
      </span>
      <input
        ref={inputRef}
        className="command-input"
        aria-label="Kommando"
        role="combobox"
        aria-expanded={suggestions.length > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={selected >= 0 ? `${listId}-${selected}` : undefined}
        placeholder="NVDA GO · BT momentum · HELP   ( / )"
        spellCheck={false}
        autoComplete="off"
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
          setSelected(-1)
          setHistoryPos(null)
        }}
        onFocus={() => {
          clearTimeout(blurTimer.current)
          setOpen(true)
        }}
        // Kort fördröjning så att ett klick på ett förslag hinner registreras först.
        onBlur={() => {
          blurTimer.current = setTimeout(() => setOpen(false), 120)
        }}
        onKeyDown={onKeyDown}
      />
      {message && (
        <span
          className={message.error ? 'command-message status-error' : 'command-message muted'}
          role={message.error ? 'alert' : 'status'}
        >
          {message.text}
        </span>
      )}
      {suggestions.length > 0 && (
        <ul className="command-suggestions" id={listId} role="listbox">
          {suggestions.map((s, i) => (
            <li
              key={s.value}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === selected}
              className={i === selected ? 'selected' : ''}
              onMouseDown={(e) => {
                e.preventDefault()
                if (s.value.endsWith(' ')) setText(s.value)
                else execute(s.value)
              }}
            >
              <span className="amber">{s.label}</span>
              <span className="muted">{s.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
