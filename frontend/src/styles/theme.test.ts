/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

// Läses från disk: Vitest gör om CSS-importer till tomma strängar.
const css = readFileSync('src/styles/theme.css', 'utf8') // Vitest körs från frontend/

// WCAG 2.1: relativ luminans och kontrastförhållande.
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi! + 0.05) / (lo! + 0.05)
}

function tokens(): Record<string, string> {
  const out: Record<string, string> = {}
  for (const m of css.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6})\s*;/gi)) out[m[1]!] = m[2]!
  return out
}

describe('designsystemet', () => {
  const t = tokens()
  const backgrounds = ['bg', 'bg-panel', 'bg-raised', 'bg-hover', 'bg-selected']
  // Brödtext och siffror kräver 4,5:1 (WCAG AA). Den dämpade texten används bara för etiketter.
  const texts = ['text', 'text-muted', 'amber', 'up', 'down', 'info', 'warn']

  it('har alla färger som komponenterna använder', () => {
    for (const name of [...backgrounds, ...texts, 'text-dim', 'line', 'line-strong']) {
      expect(t[name], name).toMatch(/^#[0-9a-f]{6}$/i)
    }
  })

  it.each(texts)('textfärgen %s har minst 4,5:1 mot alla bakgrunder', (name) => {
    for (const bg of backgrounds) {
      expect(contrast(t[name]!, t[bg]!), `${name} mot ${bg}`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('etiketter (text-dim) har minst 3:1 mot alla bakgrunder', () => {
    for (const bg of backgrounds) {
      expect(contrast(t['text-dim']!, t[bg]!), bg).toBeGreaterThanOrEqual(3)
    }
  })

  it('räknar kontrast rätt', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5)
    expect(contrast('#777777', '#ffffff')).toBeCloseTo(4.48, 2)
  })
})
