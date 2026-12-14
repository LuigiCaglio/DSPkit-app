// The 4x4 matrix functions Plotly's core needs, in place of the gl-mat4
// package (vite.config.js aliases `gl-mat4` here). Written for this app from
// the definitions; tested against gl-mat4 in tests/frontend/mat4.test.mjs.
//
// Matrices are 16-element arrays in column-major order, as in gl-mat4 and
// WebGL: element (row i, column j) is m[4 * j + i]. As in gl-mat4, `out` may
// be the same array as an input.

/** out = a * b. */
function multiply(out, a, b) {
  const c = new Array(16)
  for (let j = 0; j < 4; j++) {
    for (let i = 0; i < 4; i++) {
      let s = 0
      for (let k = 0; k < 4; k++) s += a[4 * k + i] * b[4 * j + k]
      c[4 * j + i] = s
    }
  }
  for (let n = 0; n < 16; n++) out[n] = c[n]
  return out
}

/**
 * out = inverse of a, by Gauss-Jordan elimination with partial pivoting.
 * Returns null, leaving out unchanged, when a is singular.
 */
function invert(out, a) {
  // augmented rows [A | I], row-major for the elimination
  const m = []
  for (let i = 0; i < 4; i++) {
    const row = new Array(8).fill(0)
    for (let j = 0; j < 4; j++) row[j] = a[4 * j + i]
    row[4 + i] = 1
    m.push(row)
  }
  for (let col = 0; col < 4; col++) {
    let piv = col
    for (let r = col + 1; r < 4; r++) {
      if (Math.abs(m[r][col]) > Math.abs(m[piv][col])) piv = r
    }
    if (m[piv][col] === 0) return null
    if (piv !== col) {
      const t = m[piv]
      m[piv] = m[col]
      m[col] = t
    }
    const p = m[col][col]
    for (let j = 0; j < 8; j++) m[col][j] /= p
    for (let r = 0; r < 4; r++) {
      if (r === col) continue
      const f = m[r][col]
      if (f === 0) continue
      for (let j = 0; j < 8; j++) m[r][j] -= f * m[col][j]
    }
  }
  for (let i = 0; i < 4; i++) {
    for (let j = 0; j < 4; j++) out[4 * j + i] = m[i][4 + j]
  }
  return out
}

/** out = the rotation matrix of the unit quaternion q = [x, y, z, w]. */
function fromQuat(out, q) {
  const x = q[0], y = q[1], z = q[2], w = q[3]
  // first column
  out[0] = 1 - 2 * (y * y + z * z)
  out[1] = 2 * (x * y + w * z)
  out[2] = 2 * (x * z - w * y)
  out[3] = 0
  // second column
  out[4] = 2 * (x * y - w * z)
  out[5] = 1 - 2 * (x * x + z * z)
  out[6] = 2 * (y * z + w * x)
  out[7] = 0
  // third column
  out[8] = 2 * (x * z + w * y)
  out[9] = 2 * (y * z - w * x)
  out[10] = 1 - 2 * (x * x + y * y)
  out[11] = 0
  // no translation
  out[12] = 0
  out[13] = 0
  out[14] = 0
  out[15] = 1
  return out
}

module.exports = { multiply, invert, fromQuat }
