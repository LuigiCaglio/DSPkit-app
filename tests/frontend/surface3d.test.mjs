// The 3D time-frequency surface: a 'surface' trace from plotSpec.js, drawn by
// the app's own renderer (surface3d.js + scene3d.js) rather than Plotly.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildPlot } from '../../frontend/src/lib/plotSpec.js'
import { surfaceScene, Z_HEIGHT } from '../../frontend/src/lib/surface3d.js'
import { colorTable } from '../../frontend/src/lib/colorscales.js'
import { T } from './helpers.mjs'

const grid = (nx, ny) => ({
  times: Array.from({ length: nx }, (_, i) => i * 0.5),
  freqs: Array.from({ length: ny }, (_, j) => j * 2),
  magnitude: Array.from({ length: ny }, (_, j) => Array.from({ length: nx }, (_, i) => 1 + i + 10 * j)),
})

test('the 3D toggle turns every time-frequency tab into a surface, with titled axes', () => {
  for (const tab of ['stft', 'cwt']) {
    const s = buildPlot(tab, grid(4, 3), { T, tf: { db: true, surface3d: true } })
    assert.equal(s.traces[0].type, 'surface')
    assert.equal(s.layout.scene.xaxis.title.text, 'Time [s]')
    assert.equal(s.layout.scene.yaxis.title.text, 'Frequency [Hz]')
    assert.match(s.layout.scene.zaxis.title.text, /dB/)
  }
  const flat = buildPlot('stft', grid(4, 3), { T, tf: { surface3d: false } })
  assert.equal(flat.traces[0].type, 'heatmap')
})

test('a large surface is thinned to at most 160 x 160 points', () => {
  const s = buildPlot('stft', grid(1000, 400), { T, tf: { surface3d: true } })
  const t = s.traces[0]
  assert.ok(t.x.length <= 160 && t.y.length <= 160)
  assert.equal(t.z.length, t.y.length)
  assert.equal(t.z[0].length, t.x.length)
})

test('one face per grid cell, coloured by its mean value, in the unit box', () => {
  const tr = { x: [0, 1, 2], y: [10, 20], z: [[0, 1, 2], [3, 4, 5]], colorscale: 'Viridis', cmin: 0, cmax: 5 }
  const { scene, bounds, ranges } = surfaceScene(tr)
  assert.equal(scene.tris.length, 2)
  assert.deepEqual(ranges, { x: [0, 2], y: [10, 20], z: [0, 5] })
  assert.deepEqual(bounds.z, [0, Z_HEIGHT])
  const table = colorTable('Viridis')
  // first cell: mean of 0, 1, 4, 3 = 2, i.e. 40% up the ramp
  assert.equal(scene.tris[0].fill, table[Math.round(0.4 * 255)])
  for (const f of scene.tris) for (const p of f.pts) {
    assert.ok(p[0] >= 0 && p[0] <= 1 && p[1] >= 0 && p[1] <= 1 && p[2] >= 0 && p[2] <= Z_HEIGHT)
  }
  assert.equal(scene.hoverPoints.length, 6)
  assert.match(scene.hoverPoints[5].text, /^2 s, 20 Hz: 5$/)
})

test('faces with a missing value are left out rather than drawn as spikes', () => {
  const tr = { x: [0, 1, 2], y: [0, 1], z: [[0, NaN, 2], [3, 4, 5]], colorscale: 'Magma' }
  const { scene } = surfaceScene(tr)
  assert.equal(scene.tris.length, 0)
  assert.equal(scene.hoverPoints.length, 5)
})

test('the WebGL faces match the canvas faces: two triangles per cell, same colour', () => {
  const tr = { x: [0, 1, 2], y: [10, 20], z: [[0, 1, 2], [3, 4, 5]], colorscale: 'Viridis', cmin: 0, cmax: 5 }
  const { scene } = surfaceScene(tr)
  const { positions, colors } = scene.faces
  assert.equal(positions.length, scene.tris.length * 6 * 3)
  assert.equal(colors.length, positions.length)
  // first triangle = corners 0, 1, 2 of the first cell
  assert.deepEqual([...positions.slice(0, 9)].map(v => +v.toFixed(6)),
                   scene.tris[0].pts.slice(0, 3).flat().map(v => +v.toFixed(6)))
  assert.equal(`rgb(${colors[0]},${colors[1]},${colors[2]})`, scene.tris[0].fill)
})
