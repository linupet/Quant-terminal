import {
  ColorType,
  CrosshairMode,
  type ChartOptions,
  type DeepPartial,
  type IChartApi,
} from 'lightweight-charts'

export type ChartColors = {
  bg: string
  text: string
  grid: string
  line: string
  amber: string
  up: string
  down: string
  muted: string
}

const FALLBACK: ChartColors = {
  bg: '#0a0a0a',
  text: '#9a9a9a',
  grid: '#1a1a1a',
  line: '#262626',
  amber: '#ffb000',
  up: '#3ddc84',
  down: '#ff5c5c',
  muted: '#9a9a9a',
}

/** Grafens färger ur terminalens CSS-variabler (styles/theme.css). */
export function chartColors(): ChartColors {
  const css = getComputedStyle(document.documentElement)
  const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback
  return {
    bg: v('--bg-panel', FALLBACK.bg),
    text: v('--text-muted', FALLBACK.text),
    grid: v('--bg-raised', FALLBACK.grid),
    line: v('--line', FALLBACK.line),
    amber: v('--amber', FALLBACK.amber),
    up: v('--up', FALLBACK.up),
    down: v('--down', FALLBACK.down),
    muted: v('--text-muted', FALLBACK.muted),
  }
}

const number = new Intl.NumberFormat('sv-SE', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/** Gemensamma inställningar: terminalens färger, svenska tal och TradingViews attribution. */
export function baseOptions(c: ChartColors): DeepPartial<ChartOptions> {
  return {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: c.bg },
      textColor: c.text,
      fontFamily:
        getComputedStyle(document.documentElement).getPropertyValue('--font-mono') || 'monospace',
      fontSize: 11,
      // Licensen (Apache-2.0 med NOTICE) kräver en länk till TradingView. Logotypen räcker.
      attributionLogo: true,
    },
    grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: { color: c.amber, labelBackgroundColor: c.amber },
      horzLine: { color: c.amber, labelBackgroundColor: c.amber },
    },
    rightPriceScale: { borderColor: c.line },
    // Standardgränsen 0,5 px per stapel gör att långa perioder (MAX, körningar över flera
    // år) inte får plats och bara de senaste åren visas. Med en lägre gräns ryms allt.
    timeScale: { borderColor: c.line, minBarSpacing: 0.01 },
    localization: { locale: 'sv-SE', priceFormatter: (p: number) => number.format(p) },
  }
}

/**
 * Visar hela datan igen när grafens behållare ändrar storlek. Grafen får ofta sin data
 * innan panelen har fått sin storlek, och då skulle bara en del av perioden synas.
 */
export function fitOnResize(el: HTMLElement, chart: IChartApi): () => void {
  let last = ''
  const observer = new ResizeObserver(([entry]) => {
    const { width, height } = entry?.contentRect ?? { width: 0, height: 0 }
    const size = `${Math.round(width)}x${Math.round(height)}`
    if (width > 0 && height > 0 && size !== last) {
      last = size
      chart.timeScale().fitContent()
    }
  })
  observer.observe(el)
  return () => observer.disconnect()
}
