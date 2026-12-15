/**
 * A small 3D renderer on a 2D canvas: wireframes, surfaces, arrows and
 * markers, with an axis box (grid, ticks, titles) and hover picking.
 *
 * The scenes are a few hundred nodes, or a surface of some ten thousand
 * faces, so an orthographic projection and the painter's algorithm (draw
 * every primitive from the farthest to the nearest) are enough. Pure
 * functions of a camera and a scene, so they can be tested.
 *
 * World axes: z up. The camera looks at the centre of `bounds` from the
 * direction given by `yaw` (degrees about z) and `pitch` (degrees above the
 * xy plane), and draws `zoom` times the size that fits the bounds.
 *
 * A scene is
 *   {
 *     tris:   [{ pts: [p, p, p] or [p, p, p, p], fill, stroke, strokeWidth }],
 *     lines:  [{ pts: [p, p, ...], color, width, dash }],
 *     arrows: [{ from: p, to: p, color, width }],
 *     points: [{ p, r, fill, stroke, strokeWidth, shape, label, labelColor, hover }],
 *     hoverPoints: [{ p, text }],
 *   }
 * with p = [x, y, z]; a missing z reads as 0. Every list is optional. `hover`
 * and `hoverPoints` are what pick() finds under the mouse; hoverPoints are
 * not drawn.
 */

/**
 * The geometry previews (Load step, geometry editor): surfaces, elements in
 * blue, nodes, and sensor nodes in green, each labeled. nodes: [[x, y, z]],
 * elements: [[i, j, ...]], surfaces: [[a, b, c]]; indices out of range are
 * skipped, as the editor can hold a half-typed geometry.
 */
export function geometryScene({ nodes, elements = [], surfaces = [], labels = [], sensorNodes = new Set() },
                              labelColor) {
  const ok = (i) => Number.isInteger(i) && i >= 0 && i < nodes.length
  const tris = surfaces.filter(t => t.length >= 3 && t.slice(0, 3).every(ok)).map(t => ({
    pts: t.slice(0, 3).map(i => nodes[i]),
    fill: 'rgba(79, 142, 247, 0.15)', stroke: 'rgba(79, 142, 247, 0.3)',
  }))
  const lines = elements.filter(e => e.length >= 2 && e.every(ok)).map(e => ({
    pts: e.map(i => nodes[i]), color: '#4f8ef7', width: 2,
  }))
  const points = nodes.map((p, i) => sensorNodes.has(i)
    ? { p, r: 4.5, fill: '#2ca02c', stroke: '#fff', label: labels[i], labelColor }
    : { p, r: 3, fill: '#6aa3ff', label: labels[i], labelColor })
  for (let i = 0; i < points.length; i++) {
    const [x, y, z] = nodes[i]
    points[i].hover = `${labels[i] ?? i}${sensorNodes.has(i) ? ' (sensor)' : ''}: `
      + `(${fmtTick(x)}, ${fmtTick(y)}, ${fmtTick(z ?? 0)})`
  }
  return { tris, lines, points }
}

export const GEOMETRY_LEGEND = [
  { label: 'Node', color: '#6aa3ff' },
  { label: 'Sensor', color: '#2ca02c' },
]

/** Camera presets: looking down z (XY), along +y (XZ), along -x (YZ), and oblique. */
export const VIEWS = {
  XY: { yaw: -90, pitch: 90 },
  XZ: { yaw: -90, pitch: 0 },
  YZ: { yaw: 0, pitch: 0 },
  '3D': { yaw: 45, pitch: 35.264 },
}

/** Axis colors, shared with the sensor arrows: x red, y green, z blue. */
export const AXIS_COLORS = ['#ff6b6b', '#51cf66', '#339af0']

/**
 * A camera at a preset. `fit` is the direction the drawing is sized for: it
 * stays at the preset while the user turns the view, so the scale does not
 * change with the angle.
 */
export function camera(view = '3D') {
  // a preset's name, or any { yaw, pitch }
  const v = typeof view === 'object' && view ? { yaw: view.yaw, pitch: view.pitch }
    : VIEWS[view] ?? VIEWS['3D']
  return { ...v, zoom: 1, panX: 0, panY: 0, fit: { ...v } }
}

const RAD = Math.PI / 180

/**
 * Screen basis of a camera: `r` points right, `u` up, `d` from the target
 * towards the eye (a larger p.d is nearer the viewer).
 */
export function basis(cam) {
  const y = cam.yaw * RAD, p = cam.pitch * RAD
  const cy = Math.cos(y), sy = Math.sin(y), cp = Math.cos(p), sp = Math.sin(p)
  return {
    r: [-sy, cy, 0],
    u: [-sp * cy, -sp * sy, cp],
    d: [cp * cy, cp * sy, sp],
  }
}

/** Bounds {x: [lo, hi], y, z} of any number of node arrays. */
export function boundsOf(...nodeArrays) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity]
  for (const nodes of nodeArrays) {
    for (const n of nodes) {
      for (let k = 0; k < 3; k++) {
        const v = n[k] ?? 0
        if (v < lo[k]) lo[k] = v
        if (v > hi[k]) hi[k] = v
      }
    }
  }
  if (!(lo[0] <= hi[0])) return { x: [0, 1], y: [0, 1], z: [0, 1] }
  return { x: [lo[0], hi[0]], y: [lo[1], hi[1]], z: [lo[2], hi[2]] }
}

/**
 * The numbers behind projector(): the box centre `c`, the camera basis
 * (r, u, d), the scale `s` in pixels per world unit, the screen origin
 * (ox, oy), and `radius`, the box's half-diagonal (|depth| never exceeds
 * it). Shared with the WebGL surface (gl3d.js), so both draw the same view.
 */
export function viewTransform(cam, bounds, W, H, fill = 0.96) {
  const { r, u, d } = basis(cam)
  const c = [0, 1, 2].map(k => {
    const b = bounds[['x', 'y', 'z'][k]]
    return (b[0] + b[1]) / 2
  })
  const half = [bounds.x, bounds.y, bounds.z].map(b => (b[1] - b[0]) / 2)
  // the box's half-extents on screen, seen from the fit direction
  const f = basis(cam.fit ?? cam)
  const ext = (v) => Math.abs(half[0] * v[0]) + Math.abs(half[1] * v[1]) + Math.abs(half[2] * v[2])
  const ex = ext(f.r) || 1, ey = ext(f.u) || 1
  const s = cam.zoom * fill * Math.min(W / (2 * ex), H / (2 * ey))
  return { c, r, u, d, s, ox: W / 2 + cam.panX, oy: H / 2 + cam.panY, radius: Math.hypot(...half) || 1 }
}

/**
 * The function from a world point to [screen x, screen y, depth] in a W x H
 * canvas. The box `bounds`, seen from `cam.fit` (the camera itself when it
 * has none), fills `fill` of the canvas, times the camera zoom.
 */
export function projector(cam, bounds, W, H, fill = 0.96) {
  const { c, r, u, d, s, ox, oy } = viewTransform(cam, bounds, W, H, fill)
  return (p) => {
    const x = p[0] - c[0], y = p[1] - c[1], z = (p[2] ?? 0) - c[2]
    return [
      ox + s * (x * r[0] + y * r[1] + z * r[2]),
      oy - s * (x * u[0] + y * u[1] + z * u[2]),
      x * d[0] + y * d[1] + z * d[2],
    ]
  }
}

/** The scene's primitives, projected and ordered from the farthest to the nearest. */
export function depthSorted(scene, proj) {
  const prims = []
  for (const t of scene.tris ?? []) {
    const q = t.pts.map(proj)
    let depth = 0
    for (const c of q) depth += c[2]
    prims.push({ kind: 'tri', depth: depth / q.length, q, s: t })
  }
  for (const l of scene.lines ?? []) {
    for (let k = 1; k < l.pts.length; k++) {
      const a = proj(l.pts[k - 1]), b = proj(l.pts[k])
      prims.push({ kind: 'seg', depth: (a[2] + b[2]) / 2, q: [a, b], s: l })
    }
  }
  for (const a of scene.arrows ?? []) {
    const q = [proj(a.from), proj(a.to)]
    prims.push({ kind: 'arrow', depth: Math.max(q[0][2], q[1][2]), q, s: a })
  }
  for (const pt of scene.points ?? []) {
    const q = proj(pt.p)
    prims.push({ kind: 'point', depth: q[2], q: [q], s: pt })
  }
  // stable: equal depths keep the scene's order (surfaces, lines, points)
  return prims.map((p, i) => [p, i])
    .sort((a, b) => a[0].depth - b[0].depth || a[1] - b[1])
    .map(([p]) => p)
}

function drawArrow(ctx, a, b, color, width) {
  ctx.strokeStyle = color
  ctx.fillStyle = color
  ctx.lineWidth = width
  ctx.setLineDash([])
  ctx.beginPath()
  ctx.moveTo(a[0], a[1])
  ctx.lineTo(b[0], b[1])
  ctx.stroke()
  const len = Math.hypot(b[0] - a[0], b[1] - a[1])
  if (len < 1) return
  const head = Math.min(7, len * 0.6)
  const ang = Math.atan2(b[1] - a[1], b[0] - a[0])
  ctx.beginPath()
  ctx.moveTo(b[0], b[1])
  ctx.lineTo(b[0] - head * Math.cos(ang - 0.45), b[1] - head * Math.sin(ang - 0.45))
  ctx.lineTo(b[0] - head * Math.cos(ang + 0.45), b[1] - head * Math.sin(ang + 0.45))
  ctx.closePath()
  ctx.fill()
}

function drawPoint(ctx, q, s) {
  const r = s.r ?? 4
  ctx.setLineDash([])
  ctx.beginPath()
  if (s.shape === 'diamond') {
    ctx.moveTo(q[0], q[1] - r)
    ctx.lineTo(q[0] + r, q[1])
    ctx.lineTo(q[0], q[1] + r)
    ctx.lineTo(q[0] - r, q[1])
    ctx.closePath()
  } else {
    ctx.arc(q[0], q[1], r, 0, 2 * Math.PI)
  }
  if (s.fill) { ctx.fillStyle = s.fill; ctx.fill() }
  if (s.stroke) { ctx.strokeStyle = s.stroke; ctx.lineWidth = s.strokeWidth ?? 1; ctx.stroke() }
}

/** The x, y, z directions in the bottom-left corner, in the camera's orientation. */
function drawTriad(ctx, cam, H, textColor) {
  const { r, u } = basis(cam)
  const o = [34, H - 34], L = 22
  ctx.font = '10px var(--font-mono, monospace)'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  for (let k = 0; k < 3; k++) {
    const e = [0, 0, 0]
    e[k] = 1
    const b = [o[0] + L * (e[0] * r[0] + e[1] * r[1] + e[2] * r[2]),
               o[1] - L * (e[0] * u[0] + e[1] * u[1] + e[2] * u[2])]
    drawArrow(ctx, o, b, AXIS_COLORS[k], 1.5)
    const dx = b[0] - o[0], dy = b[1] - o[1], n = Math.hypot(dx, dy)
    // an axis seen end-on has no direction on screen: its letter sits by the origin
    const lx = n > 3 ? b[0] + 8 * dx / n : o[0] + 8, ly = n > 3 ? b[1] + 8 * dy / n : o[1] - 8
    ctx.fillStyle = textColor ?? AXIS_COLORS[k]
    ctx.fillText('XYZ'[k], lx, ly)
  }
}

/** Tick values for [lo, hi]: about `n` round numbers (1, 2 or 5 times a power of ten). */
export function niceTicks(lo, hi, n = 5) {
  if (!(hi > lo)) return [lo]
  const raw = (hi - lo) / n
  const mag = Math.pow(10, Math.floor(Math.log10(raw)))
  const f = raw / mag
  const step = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * mag
  const out = []
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) {
    out.push(Math.abs(v) < step * 1e-9 ? 0 : v)
  }
  return out
}

/** A tick or hover number: up to 4 significant digits, no trailing zeros. */
export function fmtTick(v) {
  if (v === 0) return '0'
  const a = Math.abs(v)
  if (a >= 1e5 || a < 1e-3) return v.toExponential(1).replace('e+', 'e')
  return String(+v.toPrecision(4))
}

const AXES = ['x', 'y', 'z']

/**
 * The axis box: `axes` = { x: { range, title }, y, z, grid, text }, where
 * `range` is the data interval drawn over the box's side (default: the
 * bounds themselves, for scenes drawn in data units).
 */
function axisSpec(axes, bounds) {
  return AXES.map(a => {
    const b = bounds[a]
    const r = axes[a]?.range ?? b
    const span = r[1] - r[0] || 1
    // data value -> world coordinate along this axis
    const toWorld = (v) => b[0] + (v - r[0]) / span * (b[1] - b[0])
    return { b, r, toWorld, title: axes[a]?.title ?? a.toUpperCase(), ticks: niceTicks(r[0], r[1]) }
  })
}

/** The grid on the box faces turned away from the viewer, drawn behind the scene. */
function drawAxisGrid(ctx, proj, cam, spec, color) {
  const { d } = basis(cam)
  ctx.strokeStyle = color
  ctx.lineWidth = 1
  ctx.setLineDash([])
  ctx.beginPath()
  for (let k = 0; k < 3; k++) {
    for (const side of [0, 1]) {
      // outward normal is -e_k for side 0, +e_k for side 1; seen from inside when it points away
      if ((side ? d[k] : -d[k]) >= -1e-6) continue
      const i = (k + 1) % 3, j = (k + 2) % 3
      const at = (vi, vj) => {
        const p = [0, 0, 0]
        p[k] = spec[k].b[side]
        p[i] = vi
        p[j] = vj
        return proj(p)
      }
      // lines across the face at each tick of its two axes, and its border
      for (const [u, w] of [[i, j], [j, i]]) {
        const vals = spec[u].ticks.map(spec[u].toWorld).concat(spec[u].b)
        for (const v of vals) {
          const a = u === i ? at(v, spec[w].b[0]) : at(spec[w].b[0], v)
          const b = u === i ? at(v, spec[w].b[1]) : at(spec[w].b[1], v)
          ctx.moveTo(a[0], a[1])
          ctx.lineTo(b[0], b[1])
        }
      }
    }
  }
  ctx.stroke()
}

/**
 * Tick labels and the title of each axis, along the box edge parallel to it
 * that sits lowest on screen (x and y) or furthest left (z). An axis seen
 * end-on is left out.
 */
function drawAxisLabels(ctx, proj, W, H, spec, color) {
  const centre = proj([0, 1, 2].map(k => (spec[k].b[0] + spec[k].b[1]) / 2))
  ctx.fillStyle = color
  ctx.font = '10px var(--font-mono, monospace)'
  ctx.textBaseline = 'middle'
  for (let k = 0; k < 3; k++) {
    const i = (k + 1) % 3, j = (k + 2) % 3
    let best = null
    for (const si of [0, 1]) {
      for (const sj of [0, 1]) {
        const end = (v) => {
          const p = [0, 0, 0]
          p[k] = v
          p[i] = spec[i].b[si]
          p[j] = spec[j].b[sj]
          return p
        }
        const a = proj(end(spec[k].b[0])), b = proj(end(spec[k].b[1]))
        const score = k === 2 ? -(a[0] + b[0]) : a[1] + b[1]
        if (!best || score > best.score) best = { score, end, a, b }
      }
    }
    if (Math.hypot(best.b[0] - best.a[0], best.b[1] - best.a[1]) < 30) continue
    // labels sit outside the box: away from its centre, across the edge
    const mid = [(best.a[0] + best.b[0]) / 2, (best.a[1] + best.b[1]) / 2]
    let ox = mid[0] - centre[0], oy = mid[1] - centre[1]
    const on = Math.hypot(ox, oy) || 1
    ox /= on
    oy /= on
    ctx.textAlign = ox > 0.35 ? 'left' : ox < -0.35 ? 'right' : 'center'
    for (const v of spec[k].ticks) {
      const q = proj(best.end(spec[k].toWorld(v)))
      ctx.fillText(fmtTick(v), q[0] + 10 * ox, q[1] + 10 * oy)
    }
    ctx.font = '11px var(--font-sans, sans-serif)'
    ctx.fillText(spec[k].title, mid[0] + 34 * ox, mid[1] + 30 * oy)
    ctx.font = '10px var(--font-mono, monospace)'
  }
}

/** How much of the canvas the box fills: less with axes, to leave room for their labels. */
export function fillOf(opts) {
  return opts.fill ?? (opts.axes ? 0.8 : 0.96)
}

/**
 * What is under the mouse at (x, y): the `hover` text of the nearest point,
 * or of the nearest hoverPoint, within `maxDist` pixels; the nearer to the
 * viewer wins a tie. Null when nothing is that close. `opts` as for render().
 */
export function pick(scene, cam, bounds, W, H, x, y, opts = {}, maxDist = 10) {
  const proj = projector(cam, bounds, W, H, fillOf(opts))
  let best = null
  const consider = (p, text) => {
    if (text == null) return
    const q = proj(p)
    const dist = Math.hypot(q[0] - x, q[1] - y)
    if (dist > maxDist) return
    if (!best || dist < best.dist - 1 || (dist < best.dist + 1 && q[2] > best.depth)) {
      best = { dist, depth: q[2], text, at: q }
    }
  }
  for (const pt of scene.points ?? []) consider(pt.p, pt.hover)
  for (const h of scene.hoverPoints ?? []) consider(h.p, h.text)
  return best && { text: best.text, x: best.at[0], y: best.at[1] }
}

/**
 * Draw `scene` into a W x H region of `ctx` (CSS pixels; scale the context
 * for a high-density display first). `opts.background` fills the region
 * first, `opts.triad` (default true) draws the axis directions,
 * `opts.labelFont` sets the font of the point labels, `opts.axes` (see
 * axisSpec) draws the axis box with its grid, ticks and titles,
 * `opts.fill` overrides how much of the region the box fills, and
 * `opts.layer` ('back' or 'front') draws one side of a WebGL surface.
 */
export function render(ctx, W, H, scene, cam, bounds, opts = {}) {
  // layer 'back': background and grid only; 'front': everything else, on a
  // transparent canvas. A WebGL surface (gl3d.js) goes between the two.
  const layer = opts.layer ?? 'all'
  ctx.save()
  if (opts.background && layer !== 'front') {
    ctx.fillStyle = opts.background
    ctx.fillRect(0, 0, W, H)
  } else {
    ctx.clearRect(0, 0, W, H)
  }
  const proj = projector(cam, bounds, W, H, fillOf(opts))
  const axes = opts.axes && axisSpec(opts.axes, bounds)
  if (axes && layer !== 'front') drawAxisGrid(ctx, proj, cam, axes, opts.axes.grid ?? 'rgba(128, 128, 128, 0.25)')
  if (layer === 'back') {
    ctx.restore()
    return
  }
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  for (const p of depthSorted(scene, proj)) {
    const s = p.s
    if (p.kind === 'tri') {
      ctx.setLineDash([])
      ctx.beginPath()
      ctx.moveTo(p.q[0][0], p.q[0][1])
      for (let k = 1; k < p.q.length; k++) ctx.lineTo(p.q[k][0], p.q[k][1])
      ctx.closePath()
      if (s.fill) { ctx.fillStyle = s.fill; ctx.fill() }
      if (s.stroke) { ctx.strokeStyle = s.stroke; ctx.lineWidth = s.strokeWidth ?? 0.5; ctx.stroke() }
    } else if (p.kind === 'seg') {
      ctx.strokeStyle = s.color
      ctx.lineWidth = s.width ?? 1
      ctx.setLineDash(s.dash ?? [])
      ctx.beginPath()
      ctx.moveTo(p.q[0][0], p.q[0][1])
      ctx.lineTo(p.q[1][0], p.q[1][1])
      ctx.stroke()
    } else if (p.kind === 'arrow') {
      drawArrow(ctx, p.q[0], p.q[1], s.color, s.width ?? 2)
    } else {
      drawPoint(ctx, p.q[0], s)
    }
  }
  // labels on top, so a node drawn later does not hide one
  ctx.font = opts.labelFont ?? '10px var(--font-mono, monospace)'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'alphabetic'
  for (const pt of scene.points ?? []) {
    if (pt.label == null || pt.label === '') continue
    const q = proj(pt.p)
    ctx.fillStyle = pt.labelColor ?? '#a0aec0'
    ctx.fillText(String(pt.label), q[0], q[1] - (pt.r ?? 4) - 4)
  }
  if (axes) drawAxisLabels(ctx, proj, W, H, axes, opts.axes.text ?? '#a0aec0')
  if (opts.triad !== false) drawTriad(ctx, cam, H, opts.triadTextColor)
  ctx.restore()
}
