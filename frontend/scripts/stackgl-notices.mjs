// Write licenses/plotly-stackgl-<plotly version>.txt: the license of every
// package inside plotly.js/stackgl_modules/index.js.
//
// Plotly's 3D traces (scatter3d, mesh3d, surface, ...) load that file, which
// Plotly builds with webpack before publishing: about 150 npm packages are
// already inlined in it. Rollup sees one module, so the notices plugin cannot
// find those packages in the bundle; it appends this file instead whenever
// the stackgl bundle is in the build (see third-party-notices.mjs).
//
// The packages are not installed in node_modules (only their lockfile ships
// with plotly.js), so this script installs that lockfile into a temporary
// folder with install scripts disabled, follows the runtime dependencies of
// the entries in stackgl_modules/main.js, and writes their licenses. glslify
// is skipped: it is a browserify transform that runs while the bundle is
// built, and none of its code is in it.
//
// Run after changing the plotly.js version:
//     node scripts/stackgl-notices.mjs
// Needs npm and network access (or a warm npm cache).
import { readFileSync, writeFileSync, existsSync, mkdirSync, mkdtempSync, copyFileSync, rmSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { tmpdir } from 'node:os'
import { execSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { describe, block } from './third-party-notices.mjs'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const PLOTLY = join(ROOT, 'node_modules', 'plotly.js')
const STACKGL = join(PLOTLY, 'stackgl_modules')
const BUILD_ONLY = new Set(['glslify'])

// Packages that publish no license file. numeric's license.txt and
// resources/LICENSE.quadprog are in its repository (github.com/sloisel/numeric),
// not in the npm package; its file also carries David Bau's seedrandom under
// BSD, copied from it below. weak-map states its license in its file header.
const MIT_GRANT = `Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.`

// The comment block in `file` that starts at the line matching `start`,
// without the comment markers.
function commentBlock(file, start) {
  const lines = readFileSync(file, 'utf8').split(/\r?\n/)
  const i = lines.findIndex((l) => start.test(l))
  if (i < 0) throw new Error(`no ${start} in ${file}`)
  const out = []
  for (let j = i; j < lines.length && lines[j].startsWith('//'); j++) {
    out.push(lines[j].replace(/^\/\/ ?/, ''))
  }
  return out.join('\n').trim()
}

// numeric's package.json names no license.
const LICENSE = { numeric: 'MIT, with BSD-3-Clause seedrandom' }

const TEXT = {
  numeric: (dir) => [
    'License: MIT (from license.txt in the numeric repository)',
    '',
    'Numeric Javascript',
    'Copyright (C) 2011 by Sébastien Loisel',
    '',
    MIT_GRANT,
    '',
    '--- quadprog port (resources/LICENSE.quadprog): MIT',
    '',
    'Copyright (c) 2011 Alberto Santini <albertosantini@gmail.com>',
    '',
    MIT_GRANT,
    '',
    '--- seedrandom, inlined in numeric-1.2.6.js:',
    '',
    commentBlock(join(dir, 'numeric-1.2.6.js'), /^\/\/ LICENSE \(BSD\):/),
  ].join('\n'),
  'weak-map': (dir) => commentBlock(join(dir, 'weak-map.js'), /^\/\/ Copyright/) +
    '\n\nThe Apache License 2.0 text: http://www.apache.org/licenses/LICENSE-2.0',
}

const version = JSON.parse(readFileSync(join(PLOTLY, 'package.json'), 'utf8')).version
const entries = [...readFileSync(join(STACKGL, 'main.js'), 'utf8')
  .matchAll(/require\(['"]([^'"]+)['"]\)/g)].map((m) => m[1])

const tmp = mkdtempSync(join(tmpdir(), 'stackgl-'))
try {
  copyFileSync(join(STACKGL, 'package.json'), join(tmp, 'package.json'))
  copyFileSync(join(STACKGL, 'package-lock.json'), join(tmp, 'package-lock.json'))
  execSync('npm ci --ignore-scripts --no-audit --no-fund', { cwd: tmp, stdio: 'inherit' })

  // Node's lookup: the nearest node_modules/<name> going up from `from`.
  const resolve = (name, from) => {
    for (let dir = from; dir.startsWith(tmp); dir = dirname(dir)) {
      const c = join(dir, 'node_modules', name)
      if (existsSync(join(c, 'package.json'))) return c
      if (dir === tmp) break
    }
    return null
  }

  const seen = new Map()
  const stack = entries.map((n) => [n, tmp])
  while (stack.length) {
    const [name, from] = stack.pop()
    const dir = resolve(name, from)
    if (!dir || seen.has(dir)) continue
    seen.set(dir, true)
    const pj = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'))
    for (const d of Object.keys(pj.dependencies || {})) {
      if (!BUILD_ONLY.has(d)) stack.push([d, dir])
    }
  }

  const pkgs = [...seen.keys()]
    .map((dir) => {
      const p = describe(dir)
      if (p.text || !TEXT[p.name]) return p
      const license = p.license === 'UNKNOWN' ? LICENSE[p.name] : p.license
      return { ...p, license, text: TEXT[p.name](dir) }
    })
    .sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version))
  const missing = pkgs.filter((p) => !p.text).map((p) => p.name)
  const head = [
    `Packages inside plotly.js ${version} stackgl_modules/index.js`,
    '(pre-built by Plotly; used by its 3D traces)',
    '',
    `${pkgs.length} packages.`,
    '',
  ].join('\n')
  mkdirSync(join(ROOT, 'licenses'), { recursive: true })
  const out = join(ROOT, 'licenses', `plotly-stackgl-${version}.txt`)
  writeFileSync(out, head + pkgs.map(block).join('\n'))
  console.log(`wrote ${out}: ${pkgs.length} packages` +
              (missing.length ? `; no license file in: ${missing.join(', ')}` : ''))
} finally {
  rmSync(tmp, { recursive: true, force: true })
}
