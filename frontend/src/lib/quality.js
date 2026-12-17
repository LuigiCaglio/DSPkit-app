// Inspect original values only. A thinned plot cannot establish timing quality.
export function timing(t) {
  const d = []
  let invalid = 0, repeated = 0, reversed = 0
  for (let i = 0; i < t.length; i++) {
    if (!Number.isFinite(t[i])) { invalid++; continue }
    if (!i || !Number.isFinite(t[i-1])) continue
    const dt = t[i] - t[i-1]
    if (dt === 0) repeated++
    else if (dt < 0) reversed++
    else d.push(dt)
  }
  d.sort((a,b) => a-b)
  const m = d.length >> 1
  const median = d.length % 2 ? d[m] : (d[m-1] + d[m]) / 2
  let irregular = 0, missing = 0
  for (const dt of d) {
    const ratio = dt / median
    if (Math.abs(ratio - 1) > 0.01000001) irregular++
    // Only near-integer multiples support a dropout estimate.
    if (ratio >= 1.99 && Math.abs(ratio - Math.round(ratio)) <= 0.01000001)
      missing += Math.round(ratio) - 1
  }
  return { invalid, repeated, reversed, irregular, missing, median, intervals: d.length }
}

export function spectrumLimits(fs, count, target) {
  if (!Number.isFinite(fs) || fs <= 0 || count < 2) return null
  const output = target > 0 && Math.abs(target-fs) > 0.01 ? target : fs
  return { nyquist: output / 2, spacing: fs / count,
    cutoff: output < fs ? output * 0.4 : null, up: output > fs }
}
