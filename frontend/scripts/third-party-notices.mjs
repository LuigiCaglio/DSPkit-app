// Vite plugin: write dist/THIRD_PARTY_NOTICES.txt at build time.
//
// The bundle contains code from npm packages (Plotly and its dependencies,
// the Svelte runtime). VENDORED lists files copied from public/ verbatim.
// Their licenses ask that the copyright notice travel with every copy, so
// the build lists each package that actually ended up in the bundle, with
// its version, license and license text.  Only modules Rollup kept are
// listed, not everything in package-lock.json.
//
// Plotly's 3D traces load stackgl_modules/index.js, which Plotly pre-builds
// with about 150 packages inlined. Rollup sees it as one module, so when it is
// in the bundle the licenses of those packages are appended from
// licenses/plotly-stackgl-<version>.txt (written by stackgl-notices.mjs); the
// build fails if that file is missing for the installed plotly.js.
import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { join, dirname } from 'node:path'

// Files copied from public/ untouched, which Rollup does not see.
const VENDORED = [
]

function packageRoot(id) {
  const norm = id.replace(/\\/g, '/')
  const i = norm.lastIndexOf('/node_modules/')
  if (i < 0) return null
  const rest = norm.slice(i + '/node_modules/'.length).split('/')
  const name = rest[0].startsWith('@') ? `${rest[0]}/${rest[1]}` : rest[0]
  return { name, dir: norm.slice(0, i) + '/node_modules/' + name }
}

function licenseText(dir) {
  const f = readdirSync(dir).find((n) => /^(licen[cs]e|copying|notice)(\.|$)/i.test(n))
  return f ? readFileSync(join(dir, f), 'utf8').trim() : null
}

// Some MIT packages publish no license file. The MIT license asks for its
// text and the copyright notice, so those are written out with the holder
// taken from the package's "author" field.
const MIT = `Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.`

function authorName(a) {
  if (!a) return null
  return (typeof a === 'string' ? a : a.name || '').replace(/\s*[<(].*$/, '').trim() || null
}

export function describe(dir) {
  const pj = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'))
  // "license" is a string, an object with "type", or an old "licenses" array
  const lic = (typeof pj.license === 'object' ? pj.license.type : pj.license) ||
              (Array.isArray(pj.licenses) ? pj.licenses.map((l) => l.type).join(' OR ') : null)
  let text = licenseText(dir)
  const holder = authorName(pj.author)
  if (!text && lic === 'MIT' && holder) {
    text = 'MIT License (text supplied here; the package ships no license file)\n\n' +
           `Copyright (c) ${holder}\n\n${MIT}`
  }
  return { name: pj.name, version: pj.version, license: lic || 'UNKNOWN', text }
}

export const block = (p) => [
  '='.repeat(78),
  `${p.name} ${p.version}  (${p.license})` + (p.file ? `  -- shipped as ${p.file}` : ''),
  '='.repeat(78),
  p.text || `License: ${p.license} (no license file in the package)`,
  '',
].join('\n')

const STACKGL_ID = '/node_modules/plotly.js/stackgl_modules/index.js'

// The licenses of the packages inlined in Plotly's pre-built stackgl bundle,
// with their count; see the note at the top.
function stackglNotices(root) {
  const plotly = join(root, 'node_modules', 'plotly.js')
  const version = JSON.parse(readFileSync(join(plotly, 'package.json'), 'utf8')).version
  const f = join(root, 'licenses', `plotly-stackgl-${version}.txt`)
  if (!existsSync(f)) {
    throw new Error(`${f} not found: run node scripts/stackgl-notices.mjs`)
  }
  const text = readFileSync(f, 'utf8')
  return { text, n: Number(/^(\d+) packages\.$/m.exec(text)[1]) }
}

export default function thirdPartyNotices() {
  let root
  return {
    name: 'third-party-notices',
    apply: 'build',
    configResolved(cfg) { root = cfg.root },
    generateBundle(_opts, bundle) {
      const dirs = new Map()
      let stackgl = null
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue
        for (const id of Object.keys(chunk.modules)) {
          if (id.startsWith('\0')) continue
          if (!stackgl && id.replace(/\\/g, '/').endsWith(STACKGL_ID)) {
            try { stackgl = stackglNotices(root) } catch (e) { this.error(e.message) }
          }
          const p = packageRoot(id)
          if (p && !dirs.has(p.name) && existsSync(join(p.dir, 'package.json'))) {
            dirs.set(p.name, p.dir)
          }
        }
      }
      const vendored = []
      for (const v of VENDORED) {
        const dir = join(root, 'node_modules', v.pkg)
        if (existsSync(join(root, 'public', v.file)) && existsSync(dir)) {
          vendored.push({ ...describe(dir), file: v.file })
          dirs.delete(v.pkg)
        }
      }
      const pkgs = [...dirs.values()].map(describe)
        .sort((a, b) => a.name.localeCompare(b.name))
      const missing = [...pkgs, ...vendored].filter((p) => !p.text)
      if (missing.length) {
        this.warn('no license file in: ' + missing.map((p) => p.name).join(', '))
      }
      const head = [
        'Third-party software in the DSPkit-app frontend',
        '',
        'The files in this directory contain code from the packages below, each',
        'under its own license, reproduced here as the licenses require. This',
        'notice covers that code only; DSPkit-app itself is under the terms in',
        'its own LICENSE file.',
        '',
        `${pkgs.length + vendored.length} packages` +
          (stackgl ? `, plus ${stackgl.n} inside Plotly's pre-built 3D bundle (at the end).` : '.'),
        '',
      ].join('\n')
      this.emitFile({
        type: 'asset',
        fileName: 'THIRD_PARTY_NOTICES.txt',
        source: head + [...vendored, ...pkgs].map(block).join('\n') +
          (stackgl ? '\n\n' + '#'.repeat(78) + '\n' + stackgl.text : ''),
      })
    },
  }
}
