import type { ReactNode } from 'react'

/** Tillfällig panel för delar som byggs i senare issues. */
export function Placeholder({
  title,
  issue,
  children,
}: {
  title: string
  issue: number
  children?: ReactNode
}) {
  return (
    <div className="notice">
      <h2>{title}</h2>
      {children}
      <p className="muted">Byggs i #{issue}.</p>
    </div>
  )
}
