import type { ReactNode } from 'react'
import { Clock } from './Clock'
import { StatusBar } from './StatusBar'

type Props = {
  /** Kommandofältet (#56) och annat i toppfältet. */
  top?: ReactNode
  children: ReactNode
}

/** Terminalens ram: toppfält, arbetsyta och statusrad. */
export function Shell({ top, children }: Props) {
  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">QUANT</span>
        <div className="topbar-slot">{top}</div>
        <Clock />
      </header>
      <main className="workspace">{children}</main>
      <StatusBar />
    </div>
  )
}
