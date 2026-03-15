/**
 * useMoodColor.ts — Sets full-page mood atmosphere based on analysis regime.
 * Changes CSS variables on <html> to drive the radial glow in style.css.
 */

const MOODS: Record<string, { r: number; g: number; b: number }> = {
  ACCUMULATION: { r: 16,  g: 185, b: 129 }, // emerald
  STEALTH:      { r: 59,  g: 130, b: 246 }, // blue
  DISTRIBUTION: { r: 239, g: 68,  b: 68  }, // red
  TOP:          { r: 245, g: 158, b: 11  }, // amber
  NEUTRAL:      { r: 0,   g: 0,   b: 0   },
}

function getMood(regime: string) {
  if (regime.includes('ACCUMULATION')) return MOODS.ACCUMULATION
  if (regime.includes('STEALTH'))      return MOODS.STEALTH
  if (regime.includes('DISTRIBUTION') || regime.includes('TOP PROXIMITY')) return MOODS.DISTRIBUTION
  if (regime.includes('TOP'))          return MOODS.TOP
  return MOODS.NEUTRAL
}

let resetTimer: ReturnType<typeof setTimeout> | null = null

export function applyMoodColor(regime: string, durationMs = 12000) {
  const { r, g, b } = getMood(regime)
  const html = document.documentElement

  html.style.setProperty('--mood-r', String(r))
  html.style.setProperty('--mood-g', String(g))
  html.style.setProperty('--mood-b', String(b))
  html.style.setProperty('--mood-opacity', '0.07')

  if (resetTimer) clearTimeout(resetTimer)
  resetTimer = setTimeout(() => {
    html.style.setProperty('--mood-opacity', '0')
  }, durationMs)
}

export function clearMoodColor() {
  document.documentElement.style.setProperty('--mood-opacity', '0')
  if (resetTimer) clearTimeout(resetTimer)
}

