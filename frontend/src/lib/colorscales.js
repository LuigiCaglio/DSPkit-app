// The colour ramps of the time-frequency views, as explicit stops.
//
// Plotly knows Viridis and Cividis by name but not Magma or Inferno: given an
// unknown name it quietly uses its default ramp, so those two menu entries
// used to draw the same picture. Passing the stops fixes that, and the 3D
// surface (Surface3D, drawn without Plotly) needs them anyway.
//
// Sampled at nine points from matplotlib's colormaps, which are public domain
// (CC0); the ramps are perceptually uniform, so linear interpolation between
// the samples stays close to the originals.

const STOPS = {
  Viridis: ['#440154', '#472d7b', '#3b528b', '#2c728e', '#21918c', '#28ae80', '#5ec962', '#addc30', '#fde725'],
  Cividis: ['#00224e', '#123570', '#3b496c', '#575d6d', '#707173', '#8a8779', '#a69d75', '#c4b56c', '#fee838'],
  Magma:   ['#000004', '#1c1044', '#4f127b', '#812581', '#b5367a', '#e55064', '#fb8761', '#fec287', '#fcfdbf'],
  Inferno: ['#000004', '#1f0c48', '#550f6d', '#88226a', '#ba3655', '#e35933', '#f98e09', '#f9cb35', '#fcffa4'],
}

/** A Plotly colorscale ([[0, c], ..., [1, c]]) for a ramp's name; unknown names pass through. */
export function plotlyScale(name) {
  const s = STOPS[name]
  if (!s) return name
  return s.map((c, i) => [i / (s.length - 1), c])
}

const hexRgb = (h) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16))

/**
 * `n` colours ('rgb(r,g,b)') evenly along a ramp, for a lookup table:
 * entry k is the colour at k / (n - 1). Unknown names give Viridis.
 */
export function colorTable(name, n = 256) {
  return colorTableRGB(name, n).map(c => `rgb(${c[0]},${c[1]},${c[2]})`)
}

/** As colorTable, with each colour as [r, g, b] (0-255). */
export function colorTableRGB(name, n = 256) {
  const s = (STOPS[name] ?? STOPS.Viridis).map(hexRgb)
  const out = []
  for (let k = 0; k < n; k++) {
    const t = k / (n - 1) * (s.length - 1)
    const i = Math.min(s.length - 2, Math.floor(t)), f = t - i
    out.push([0, 1, 2].map(j => Math.round(s[i][j] + f * (s[i + 1][j] - s[i][j]))))
  }
  return out
}

/** The ramp's stops as hex strings, top of the ramp last (for a CSS gradient). */
export function stopsOf(name) {
  return STOPS[name] ?? STOPS.Viridis
}
