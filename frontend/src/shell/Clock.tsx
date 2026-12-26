import { useEffect, useState } from 'react'
import { formatClock, TIMEZONE } from '../lib/format'

/** Svensk tid och New York-tid (där marknaden handlas). */
export function Clock({ now }: { now?: Date }) {
  const [time, setTime] = useState(() => now ?? new Date())
  useEffect(() => {
    if (now) return
    const timer = setInterval(() => setTime(new Date()), 15_000)
    return () => clearInterval(timer)
  }, [now])
  return (
    <span className="clock" aria-label="Klocka">
      STO <b>{formatClock(time, TIMEZONE)}</b> · NY <b>{formatClock(time, 'America/New_York')}</b>
    </span>
  )
}
