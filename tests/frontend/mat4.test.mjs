// The matrix functions that replace gl-mat4 in the bundle (src/vendor/mat4,
// aliased in vite.config.js) against gl-mat4 itself, which is installed as a
// dependency of plotly.js but no longer shipped.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(new URL('../../frontend/package.json', import.meta.url))
const ours = require("./src/vendor/mat4/index.cjs")
const oursFromQuat = require('./src/vendor/mat4/fromQuat.cjs')
const gl = {
  multiply: require('gl-mat4/multiply'),
  invert: require('gl-mat4/invert'),
  fromQuat: require('gl-mat4/fromQuat'),
}

// a deterministic stream of values in [-2, 2)
function rng(seed) {
  let s = seed
  return () => {
    s = (s * 1103515245 + 12345) % 2147483648
    return 4 * s / 2147483648 - 2
  }
}
const mat = (r) => Array.from({ length: 16 }, r)

function close(a, b, tol = 1e-12) {
  assert.equal(a.length, 16)
  for (let i = 0; i < 16; i++) {
    assert.ok(Math.abs(a[i] - b[i]) <= tol * (1 + Math.abs(b[i])), `element ${i}: ${a[i]} vs ${b[i]}`)
  }
}

test('multiplies as gl-mat4 does, also with out aliasing an input', () => {
  const r = rng(1)
  for (let t = 0; t < 200; t++) {
    const a = mat(r), b = mat(r)
    close(ours.multiply(new Array(16), a, b), gl.multiply(new Array(16), a, b))
    // Plotly calls multiply(out, out, m)
    const x = a.slice(), y = a.slice()
    close(ours.multiply(x, x, b), gl.multiply(y, y, b))
  }
})

test('inverts as gl-mat4 does', () => {
  const r = rng(2)
  for (let t = 0; t < 200; t++) {
    const a = mat(r)
    // well conditioned: diagonally dominant
    for (let i = 0; i < 4; i++) a[5 * i] += 8
    close(ours.invert(new Array(16), a), gl.invert(new Array(16), a), 1e-10)
  }
  // an affine transform, as Plotly's inverseTransformMatrix passes
  const m = [2, 0, 0, 0, 0, 3, 0, 0, 0, 0, 1, 0, 5, -7, 0, 1]
  close(ours.invert([], m), gl.invert([], m))
})

test('returns null for a singular matrix, as gl-mat4 does', () => {
  const s = [1, 2, 3, 4, 2, 4, 6, 8, 0, 1, 0, 0, 0, 0, 1, 0]
  assert.equal(ours.invert(new Array(16), s), null)
  assert.equal(gl.invert(new Array(16), s), null)
})

test('builds the rotation of a quaternion as gl-mat4 does', () => {
  const r = rng(3)
  for (let t = 0; t < 200; t++) {
    const q = [r(), r(), r(), r()]
    const n = Math.hypot(...q)
    const u = q.map(v => v / n)
    close(oursFromQuat(new Array(16), u), gl.fromQuat(new Array(16), u))
  }
})
