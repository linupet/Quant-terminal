import type { Point } from './convert'

export type SvgLine = { name: string; points: Point[]; color: string; width?: number }

type Props = {
  lines: SvgLine[]
  height?: number
  /** Formatering av värden på y-axeln. */
  format?: (value: number) => string
  /** Horisontell linje, till exempel 0 för drawdown eller 1 för kapital. */
  baseline?: number
  label: string
}

const WIDTH = 1000
const PAD = { left: 64, right: 8, top: 8, bottom: 18 }

/**
 * Enkel linjegraf i SVG för utskrift. Ritas direkt, utan canvas, så att den finns med
 * även när man skriver ut med Cmd+P utan att vänta på att graferna har ritats.
 */
export function SvgLines({ lines, height = 180, format = String, baseline, label }: Props) {
  const all = lines.flatMap((l) => l.points)
  if (all.length < 2) return null
  const times = [...new Set(all.map((p) => p.time))].sort()
  const index = new Map(times.map((t, i) => [t, i]))
  let lo = Math.min(...all.map((p) => p.value))
  let hi = Math.max(...all.map((p) => p.value))
  if (baseline !== undefined) {
    lo = Math.min(lo, baseline)
    hi = Math.max(hi, baseline)
  }
  if (hi === lo) hi = lo + 1
  const w = WIDTH - PAD.left - PAD.right
  const h = height - PAD.top - PAD.bottom
  const x = (t: string) => PAD.left + ((index.get(t) ?? 0) / Math.max(times.length - 1, 1)) * w
  const y = (v: number) => PAD.top + (1 - (v - lo) / (hi - lo)) * h
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${height}`}
      className="print-chart"
      role="img"
      aria-label={label}
      preserveAspectRatio="none"
    >
      <rect x={PAD.left} y={PAD.top} width={w} height={h} fill="none" stroke="#999" />
      {baseline !== undefined && (
        <line x1={PAD.left} x2={PAD.left + w} y1={y(baseline)} y2={y(baseline)} stroke="#bbb" />
      )}
      {lines.map((l) => (
        <polyline
          key={l.name}
          fill="none"
          stroke={l.color}
          strokeWidth={l.width ?? 1.5}
          vectorEffect="non-scaling-stroke"
          points={l.points.map((p) => `${x(p.time).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ')}
        />
      ))}
      <text x={PAD.left - 4} y={PAD.top + 10} textAnchor="end" fontSize="11">
        {format(hi)}
      </text>
      <text x={PAD.left - 4} y={PAD.top + h} textAnchor="end" fontSize="11">
        {format(lo)}
      </text>
      <text x={PAD.left} y={height - 4} fontSize="11">
        {times[0]}
      </text>
      <text x={PAD.left + w} y={height - 4} textAnchor="end" fontSize="11">
        {times[times.length - 1]}
      </text>
    </svg>
  )
}
