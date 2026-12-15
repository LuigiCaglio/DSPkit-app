/**
 * Coloured triangles drawn with WebGL, in the same view as scene3d.js.
 *
 * The canvas renderer sorts and fills every face on the CPU, which is fine
 * for a wireframe but takes ~100 ms a frame for a surface of ten thousand
 * faces. The GPU draws those in well under a millisecond, and its depth
 * buffer replaces the sort. Only the browser's WebGL API is used, no package.
 *
 * Faces are given as flat arrays: `positions` (x, y, z per vertex, three
 * vertices per triangle) and `colors` (r, g, b per vertex, 0-255), so each
 * face keeps one flat colour.
 */
import { viewTransform } from './scene3d.js'

const VERTEX = `
attribute vec3 pos;
attribute vec3 col;
uniform vec3 c, r, u, d;
uniform float s, dscale;
uniform vec2 o, size;
varying vec3 v;
void main() {
  vec3 p = pos - c;
  float sx = o.x + s * dot(p, r);
  float sy = o.y - s * dot(p, u);
  // nearer the viewer is a larger dot(p, d), and must win the depth test
  gl_Position = vec4(2.0 * sx / size.x - 1.0, 1.0 - 2.0 * sy / size.y, -dot(p, d) * dscale, 1.0);
  v = col;
}`

const FRAGMENT = `
precision mediump float;
varying vec3 v;
void main() { gl_FragColor = vec4(v, 1.0); }`

function compile(gl, type, src) {
  const sh = gl.createShader(type)
  gl.shaderSource(sh, src)
  gl.compileShader(sh)
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh))
  return sh
}

/**
 * A WebGL triangle drawer on `canvas`, or null when the browser offers no
 * WebGL (the caller then draws the faces with scene3d.js instead).
 */
export function createFaceRenderer(canvas) {
  // preserveDrawingBuffer: the PNG export reads the canvas after drawing
  const gl = canvas.getContext('webgl', { antialias: true, preserveDrawingBuffer: true, alpha: true })
  if (!gl) return null
  const prog = gl.createProgram()
  gl.attachShader(prog, compile(gl, gl.VERTEX_SHADER, VERTEX))
  gl.attachShader(prog, compile(gl, gl.FRAGMENT_SHADER, FRAGMENT))
  gl.linkProgram(prog)
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null
  const loc = (n) => gl.getUniformLocation(prog, n)
  const U = Object.fromEntries(['c', 'r', 'u', 'd', 's', 'dscale', 'o', 'size'].map(n => [n, loc(n)]))
  const aPos = gl.getAttribLocation(prog, 'pos'), aCol = gl.getAttribLocation(prog, 'col')
  const posBuf = gl.createBuffer(), colBuf = gl.createBuffer()
  let count = 0, faces = null

  return {
    /** Upload faces; the same `faces` object again is not re-uploaded. */
    setFaces(f) {
      if (f === faces) return
      faces = f
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf)
      gl.bufferData(gl.ARRAY_BUFFER, f.positions, gl.STATIC_DRAW)
      gl.bindBuffer(gl.ARRAY_BUFFER, colBuf)
      gl.bufferData(gl.ARRAY_BUFFER, f.colors, gl.STATIC_DRAW)
      count = f.positions.length / 3
    },

    /** Draw in a W x H (CSS pixel) view at `dpr` device pixels per CSS pixel. */
    draw(cam, bounds, W, H, fill, dpr) {
      const pw = Math.round(W * dpr), ph = Math.round(H * dpr)
      if (canvas.width !== pw || canvas.height !== ph) {
        canvas.width = pw
        canvas.height = ph
      }
      gl.viewport(0, 0, pw, ph)
      gl.clearColor(0, 0, 0, 0)
      gl.clearDepth(1)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      if (!count) return
      const t = viewTransform(cam, bounds, W, H, fill)
      gl.useProgram(prog)
      gl.enable(gl.DEPTH_TEST)
      gl.depthFunc(gl.LEQUAL)
      gl.uniform3fv(U.c, t.c)
      gl.uniform3fv(U.r, t.r)
      gl.uniform3fv(U.u, t.u)
      gl.uniform3fv(U.d, t.d)
      gl.uniform1f(U.s, t.s)
      // depth in [-radius, radius] -> clip z in (-1, 1)
      gl.uniform1f(U.dscale, 1 / (t.radius * 1.01))
      gl.uniform2f(U.o, t.ox, t.oy)
      gl.uniform2f(U.size, W, H)
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf)
      gl.enableVertexAttribArray(aPos)
      gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0)
      gl.bindBuffer(gl.ARRAY_BUFFER, colBuf)
      gl.enableVertexAttribArray(aCol)
      gl.vertexAttribPointer(aCol, 3, gl.UNSIGNED_BYTE, true, 0, 0)
      gl.drawArrays(gl.TRIANGLES, 0, count)
    },
  }
}
