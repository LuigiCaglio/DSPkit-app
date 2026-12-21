// Filters designed from an attenuation target: a passband edge and a stopband
// edge with their dB values, instead of a cutoff and an order. The design is
// done by the backend; this file only describes requests and results.
//
// Free of Svelte runes so the tests can import it under plain node.

export const FAMILIES = [
  ['butter', 'Butterworth'],
  ['cheby1', 'Chebyshev I'],
  ['cheby2', 'Chebyshev II'],
  ['ellip',  'Elliptic'],
]

export const familyName = id => FAMILIES.find(f => f[0] === id)?.[1] ?? id

export const isBand = kind => kind === 'bandpass' || kind === 'bandstop'

const given = v => v !== null && v !== undefined && v !== ''

/** The spec of the preprocessing high-pass ("hp") or low-pass ("lp") step. */
export function preprocSpec(preproc, step) {
  return {
    kind: step === 'hp' ? 'highpass' : 'lowpass',
    family: preproc[step + 'Family'],
    passEdge: preproc[step + 'Pass'],
    stopEdge: preproc[step + 'Stop'],
    loss: preproc[step + 'Loss'],
    atten: preproc[step + 'Atten'],
    zeroPhase: preproc.zeroPhase,
  }
}

/** Whether every field the design needs has a value. */
export function specComplete(spec) {
  const edges = isBand(spec.kind)
    ? [spec.passEdge, spec.passEdge2, spec.stopEdge, spec.stopEdge2]
    : [spec.passEdge, spec.stopEdge]
  return [...edges, spec.loss, spec.atten].every(given)
}

/** Whether a preprocessing filter step is on and has what it needs to run. */
export function stepOn(preproc, step) {
  if (!preproc[step + 'Enabled']) return false
  if (preproc[step + 'Mode'] === 'target') return specComplete(preprocSpec(preproc, step))
  return !!preproc[step + 'Cutoff']
}

export const isTarget = (preproc, step) => preproc[step + 'Mode'] === 'target'

/** Query parameters of a preprocessing step in target mode. */
export function stepParams(preproc, step) {
  const s = preprocSpec(preproc, step)
  return {
    [step + '_mode']: 'target',
    [step + '_pass']: s.passEdge,
    [step + '_stop']: s.stopEdge,
    [step + '_loss']: s.loss,
    [step + '_atten']: s.atten,
    [step + '_family']: s.family,
  }
}

/** Form fields of a spec, as /api/filter/design and /api/filter/apply take them. */
export function specFields(spec) {
  const out = { family: spec.family }
  const put = (key, v) => { if (given(v)) out[key] = v }
  put('pass_edge', spec.passEdge)
  put('stop_edge', spec.stopEdge)
  if (isBand(spec.kind)) {
    put('pass_edge2', spec.passEdge2)
    put('stop_edge2', spec.stopEdge2)
  }
  put('pass_loss', spec.loss)
  put('stop_atten', spec.atten)
  return out
}

const db = v => (v < 0 ? '−' + Math.abs(v).toFixed(2) : v.toFixed(2)) + ' dB'
const hz = edges => edges.join(' and ') + ' Hz'

/** The weakest value achieved at each pair of edges. */
export function achieved(design) {
  return { passband: Math.min(...design.passband_db), stopband: Math.max(...design.stopband_db) }
}

export function achievedText(design) {
  const a = achieved(design)
  return `${db(a.passband)} at the passband edge, ${db(a.stopband)} at the stopband edge` +
    (design.passes === 2 ? ' (total of both passes)' : '')
}

/** One line for the toolbar chip and reports. */
export function stepText(preproc, step, design) {
  const s = preprocSpec(preproc, step)
  const name = step === 'hp' ? 'high-pass' : 'low-pass'
  const target = `${name} target ≤${s.loss} dB at ${s.passEdge} Hz, ≥${s.atten} dB at ${s.stopEdge} Hz, ` +
    familyName(s.family)
  if (!design) return target
  const a = achieved(design)
  return `${target} order ${design.order} (achieved ${db(a.passband)} / ${db(a.stopband)})`
}

export function designText(design) {
  return `${familyName(design.family)} order ${design.order}: ≤${design.passband_loss} dB at ` +
    `${hz(design.passband)}, ≥${design.stopband_atten} dB at ${hz(design.stopband)}`
}

/** Ask the backend for a design: {design} or {error}. */
export async function requestDesign(spec, fs, signal) {
  const form = new FormData()
  form.append('fs', String(fs))
  form.append('kind', spec.kind)
  form.append('zero_phase', String(spec.zeroPhase))
  for (const [k, v] of Object.entries(specFields(spec))) form.append(k, String(v))
  try {
    const res = await fetch('/api/filter/design', { method: 'POST', body: form, signal })
    const body = await res.json()
    if (res.ok) return { design: body }
    return { error: typeof body.detail === 'string' ? body.detail : 'Check the filter fields.' }
  } catch (e) {
    if (e.name === 'AbortError') throw e
    return { error: 'The filter could not be designed. Is the app still running?' }
  }
}

/** The frequency ranges each requirement applies to. */
export function regions(design) {
  const nyq = design.freqs[design.freqs.length - 1]
  const [p1, p2] = design.passband
  const [s1, s2] = design.stopband
  return {
    lowpass:  { pass: [[0, p1]],             stop: [[s1, nyq]] },
    highpass: { pass: [[p1, nyq]],           stop: [[0, s1]] },
    bandpass: { pass: [[p1, p2]],            stop: [[0, s1], [s2, nyq]] },
    bandstop: { pass: [[0, p1], [p2, nyq]],  stop: [[s1, s2]] },
  }[design.kind]
}

/** A typed display floor as a level below 0 dB, or null for Auto. */
export function floorLevel(value) {
  if (!given(value)) return null
  const n = Number(value)
  return Number.isFinite(n) && n !== 0 ? -Math.abs(n) : null
}

/**
 * The response plot: its ranges, shaded forbidden regions and notes. The floor
 * only sets the lower limit of the axis; no value is changed.
 */
export function responsePlot(design, floor, theme) {
  const level = floorLevel(floor)
  const lowest = Math.min(...design.response_db)
  // Auto: deep enough to show the requirement with room to spare.
  const auto = -Math.ceil((design.stopband_atten + 40) / 20) * 20
  const bottom = level ?? Math.max(auto, Math.floor(lowest / 10) * 10)
  const top = 5
  const nyq = design.freqs[design.freqs.length - 1]
  const r = regions(design)
  const rect = (x0, x1, y0, y1, color) => ({
    type: 'rect', xref: 'x', yref: 'y', x0, x1, y0, y1,
    fillcolor: color, opacity: 0.16, line: { width: 1, color },
  })
  const shapes = [
    ...r.pass.map(([a, b]) => rect(a, b, -1000, -design.passband_loss, theme.warning)),
    ...r.stop.map(([a, b]) => rect(a, b, -design.stopband_atten, top, theme.danger)),
  ]
  const notes = []
  if (level !== null) notes.push(`Display floor ${String(level).replace('-', '−')} dB (display only)`)
  else if (lowest < bottom) notes.push(`Curve continues below ${String(bottom).replace('-', '−')} dB`)
  return {
    x: [0, nyq],
    y: [bottom, top],
    shapes,
    note: notes.join(''),
  }
}
