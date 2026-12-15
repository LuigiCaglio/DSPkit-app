// A Plotly-style surface trace ({ x, y, z, colorscale, cmin, cmax }) as a
// scene for scene3d.js: one coloured face per grid cell, and every grid
// point as a hover target. Pure, so it is testable without a browser.
//
// The scene lives in a unit box (time and frequency over [0, 1], the value
// over [0, Z_HEIGHT]) because the three axes have unrelated units; the axis
// box maps its tick values back to data through `axes[*].range`.

import { colorTable, colorTableRGB } from './colorscales.js'
import { fmtTick } from './scene3d.js'

export const Z_HEIGHT = 0.6

function finiteRange(rows) {
  let lo = Infinity, hi = -Infinity
  for (const row of rows) {
    for (const v of row) {
      if (Number.isFinite(v)) {
        if (v < lo) lo = v
        if (v > hi) hi = v
      }
    }
  }
  return lo <= hi ? [lo, hi] : [0, 1]
}

/**
 * { scene, bounds, ranges: { x, y, z }, cmin, cmax } for a surface trace.
 * z is indexed z[row][col], row along y and col along x, as Plotly's.
 * Faces with a non-finite corner are left out. The scene has the faces
 * twice: as `faces` (flat arrays, two triangles per cell, for WebGL) and as
 * `tris` (for the canvas renderer, used when the browser has no WebGL).
 */
export function surfaceScene(trace, { xUnit = 's', yUnit = 'Hz', zUnit = '' } = {}) {
  const { x, y, z } = trace
  const zr = finiteRange(z)
  const cmin = trace.cmin ?? zr[0], cmax = trace.cmax ?? zr[1]
  const xr = [x[0], x[x.length - 1]], yr = [y[0], y[y.length - 1]]
  const span = (r) => (r[1] - r[0]) || 1
  const wx = x.map(v => (v - xr[0]) / span(xr))
  const wy = y.map(v => (v - yr[0]) / span(yr))
  const wz = (v) => Z_HEIGHT * (v - zr[0]) / span(zr)

  const table = colorTable(trace.colorscale), rgb = colorTableRGB(trace.colorscale)
  const indexOf = (v) => {
    const t = (v - cmin) / ((cmax - cmin) || 1)
    return Math.max(0, Math.min(table.length - 1, Math.round(t * (table.length - 1))))
  }

  const tris = []
  const pos = [], col = []
  for (let r = 0; r + 1 < y.length; r++) {
    for (let c = 0; c + 1 < x.length; c++) {
      const a = z[r][c], b = z[r][c + 1], d = z[r + 1][c + 1], e = z[r + 1][c]
      if (!(Number.isFinite(a) && Number.isFinite(b) && Number.isFinite(d) && Number.isFinite(e))) continue
      const k = indexOf((a + b + d + e) / 4)
      const pts = [[wx[c], wy[r], wz(a)], [wx[c + 1], wy[r], wz(b)],
                   [wx[c + 1], wy[r + 1], wz(d)], [wx[c], wy[r + 1], wz(e)]]
      // a stroke in the face's own colour hides the hairline seams between faces
      tris.push({ pts, fill: table[k], stroke: table[k], strokeWidth: 0.6 })
      // the cell as two triangles, corners 0-1-2 and 0-2-3
      for (const i of [0, 1, 2, 0, 2, 3]) {
        pos.push(pts[i][0], pts[i][1], pts[i][2])
        col.push(rgb[k][0], rgb[k][1], rgb[k][2])
      }
    }
  }

  const hoverPoints = []
  const unit = zUnit ? ` ${zUnit}` : ''
  for (let r = 0; r < y.length; r++) {
    for (let c = 0; c < x.length; c++) {
      const v = z[r][c]
      if (!Number.isFinite(v)) continue
      hoverPoints.push({ p: [wx[c], wy[r], wz(v)],
                         text: `${fmtTick(x[c])} ${xUnit}, ${fmtTick(y[r])} ${yUnit}: ${fmtTick(v)}${unit}` })
    }
  }

  return {
    scene: { tris, hoverPoints,
             faces: { positions: new Float32Array(pos), colors: new Uint8Array(col) } },
    bounds: { x: [0, 1], y: [0, 1], z: [0, Z_HEIGHT] },
    ranges: { x: xr, y: yr, z: zr },
    cmin, cmax,
  }
}
