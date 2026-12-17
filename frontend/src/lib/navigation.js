export const pinKey = 'dspkit.pinnedCategories.v1'
const permanent = new Set(['overview', 'inspect', 'spectral', 'crossSignal', 'filtering'])
export const isExtra = category => !permanent.has(category.id)

export function readPins(raw, categories) {
  try {
    const ids = JSON.parse(raw)
    if (Array.isArray(ids)) return categories.filter(c => isExtra(c) && ids.includes(c.id)).map(c => c.id)
  } catch { /* Ignore damaged preferences. */ }
  return []
}

export function visibleCategories(categories, pins, active) {
  return categories.filter(c => !isExtra(c) || pins.includes(c.id) || c.id === active)
}
