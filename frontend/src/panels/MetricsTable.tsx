import type { MetricsOut } from '../api/schema'
import { signClass } from '../lib/format'
import { BENCHMARK_ROWS, formatMetric, METRIC_ROWS } from './runs'

const SIGNED = new Set(['total_return', 'cagr', 'alpha', 'sharpe', 'information_ratio'])

/** Nyckeltal för en eller flera körningar sida vid sida. */
export function MetricsTable({
  columns,
}: {
  columns: { label: string; metrics: MetricsOut | null }[]
}) {
  const benchmark = columns.find((c) => c.metrics?.benchmark)?.metrics?.benchmark
  const rows = benchmark ? [...METRIC_ROWS, ...BENCHMARK_ROWS] : METRIC_ROWS
  return (
    <table className="data-table data-table-compact metrics-table">
      {columns.length > 1 && (
        <thead>
          <tr>
            <th />
            {columns.map((c) => (
              <th key={c.label} className="num">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
      )}
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            <td className="muted">
              {row.label}
              {BENCHMARK_ROWS.includes(row) ? ` (mot ${benchmark})` : ''}
            </td>
            {columns.map((c) => {
              const value = c.metrics?.[row.key]
              return (
                <td
                  key={c.label}
                  className={`num ${SIGNED.has(row.key) ? signClass(value as number | null) : ''}`}
                >
                  {formatMetric(row, value)}
                </td>
              )
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
