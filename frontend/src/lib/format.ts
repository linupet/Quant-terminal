// Formatering för terminalen. Allt visas med svenska tecken för tal (mellanslag som
// tusentalsavgränsare, komma som decimaltecken) och svensk tid, som i kommandoraden.

const DASH = '–'

export const TIMEZONE = 'Europe/Stockholm'

function finite(x: number | null | undefined): x is number {
  return typeof x === 'number' && Number.isFinite(x)
}

export function formatNumber(x: number | null | undefined, decimals = 2): string {
  if (!finite(x)) return DASH
  return x.toLocaleString('sv-SE', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

/** Andel som procent: 0,1234 -> "12,34 %". Med `sign` får positiva tal ett plustecken. */
export function formatPercent(x: number | null | undefined, decimals = 2, sign = false): string {
  if (!finite(x)) return DASH
  const text = formatNumber(x * 100, decimals)
  return `${sign && x > 0 ? '+' : ''}${text}\u00a0%` // hårt mellanslag: bryts aldrig från talet
}

/** CSS-klass för positivt eller negativt värde. */
export function signClass(x: number | null | undefined): string {
  if (!finite(x) || x === 0) return ''
  return x > 0 ? 'up' : 'down'
}

/** Tidsstämpel (ISO) som "2026-12-26 03:00" i svensk tid. */
export function formatTime(iso: string | null | undefined, timeZone = TIMEZONE): string {
  if (!iso) return DASH
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return DASH
  const parts = new Intl.DateTimeFormat('sv-SE', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d)
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? ''
  return `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}`
}

/** Klockslag (HH:MM) i en tidszon. */
export function formatClock(d: Date, timeZone: string): string {
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(d)
}

/** Kortar ett id som 20261226T153102Z-085715 till 1226-1531 för smala fält. */
export function shortId(id: string | null | undefined): string {
  if (!id) return DASH
  const m = /^\d{4}(\d{4})T(\d{4})\d{2}Z-[0-9a-f]{6}$/.exec(id)
  return m ? `${m[1]}-${m[2]}` : id
}
