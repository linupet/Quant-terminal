import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { HoldoutOut } from '../api/schema'

/**
 * Testperiodens gräns och hur många gånger strategin har tittat på den (#71, #76).
 * Efter mer än en titt är testperioden inte längre ett oberoende test.
 */
export function HoldoutStatus({ strategy, used }: { strategy: string; used?: boolean }) {
  const [info, setInfo] = useState<{ strategy: string; data: HoldoutOut } | null>(null)

  useEffect(() => {
    let alive = true
    api.holdout(strategy).then(
      (data) => alive && setInfo({ strategy, data }),
      () => alive && setInfo(null),
    )
    return () => {
      alive = false
    }
  }, [strategy, used])

  const data = info?.strategy === strategy ? info.data : null
  // Ett oväntat svar ger ingen rad, i stället för att fälla panelen runt omkring.
  if (typeof data?.start !== 'string' || typeof data.looks_by_strategy !== 'object') return null
  const looks = data.looks_by_strategy?.[strategy] ?? 0
  const repeated = looks > 1
  const text =
    looks === 0
      ? `testperioden från ${data.start} är orörd`
      : `testperioden från ${data.start}: ${looks} ${looks === 1 ? 'titt' : 'tittar'}`
  return (
    <span
      className={repeated ? 'status-warn holdout-status' : 'muted holdout-status'}
      title={
        repeated
          ? 'Testperioden har använts mer än en gång för strategin och är inte längre ett oberoende test.'
          : `Utveckling och svep slutar ${data.last_development_day}. Titta på testperioden en gång, när strategin är bestämd (qt bt run --holdout).`
      }
    >
      {repeated ? '⚠ ' : ''}
      {text}
    </span>
  )
}
