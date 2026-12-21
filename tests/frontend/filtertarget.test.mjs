import test from 'node:test'
import assert from 'node:assert/strict'
import { achievedText, floorLevel, preprocSpec, responsePlot, specComplete, specFields, stepOn,
  stepParams, stepText } from '../../frontend/src/lib/filterTarget.js'
import { buildState, defaultPreproc } from '../../frontend/src/lib/sessionState.js'
import { settingsSnapshot } from '../../frontend/src/lib/settingsExport.js'
import { readSettings } from '../../frontend/src/lib/settingsImport.js'

const target = { ...defaultPreproc(), lpEnabled: true, lpMode: 'target', lpPass: 5, lpStop: 8 }
const theme = { warning: '#aa0', danger: '#a00' }
const design = {
  kind: 'lowpass', family: 'butter', order: 9, passes: 2, passband: [5], stopband: [8],
  passband_loss: 1, stopband_atten: 60, passband_db: [-1], stopband_db: [-64.2],
  freqs: [0, 5, 8, 50], response_db: [0, -1, -64.2, -240],
}

test('the default mode is cutoff and order, unchanged', () => {
  const p = defaultPreproc()
  assert.equal(p.hpMode, 'cutoff')
  assert.equal(p.lpMode, 'cutoff')
  assert.equal(stepOn({ ...p, lpEnabled: true, lpCutoff: 30 }, 'lp'), true)
})

test('a target step runs only once both edges are given, whatever the cutoff says', () => {
  assert.equal(stepOn(target, 'lp'), true)
  assert.equal(stepOn({ ...target, lpStop: null, lpCutoff: 30 }, 'lp'), false)
  assert.equal(stepOn({ ...target, lpEnabled: false }, 'lp'), false)
  assert.deepEqual(stepParams(target, 'lp'), { lp_mode: 'target', lp_pass: 5, lp_stop: 8,
    lp_loss: 1, lp_atten: 60, lp_family: 'butter' })
})

test('band targets need all four edges and send them', () => {
  const spec = { kind: 'bandpass', family: 'ellip', passEdge: 10, passEdge2: 20, stopEdge: 5,
    stopEdge2: null, loss: 1, atten: 40, zeroPhase: true }
  assert.equal(specComplete(spec), false)
  assert.equal(specComplete({ ...spec, stopEdge2: 30 }), true)
  assert.equal(specFields({ ...spec, stopEdge2: 30 }).stop_edge2, 30)
  assert.equal(specFields({ ...preprocSpec(target, 'lp'), passEdge2: 9 }).pass_edge2, undefined)
})

test('the chip states target, family, order and achieved values', () => {
  assert.equal(stepText(target, 'lp', design),
    'low-pass target ≤1 dB at 5 Hz, ≥60 dB at 8 Hz, Butterworth order 9 (achieved −1.00 dB / −64.20 dB)')
  assert.match(achievedText(design), /total of both passes/)
})

test('the display floor changes only the axis, and says so', () => {
  assert.equal(floorLevel(''), null)
  assert.equal(floorLevel(null), null)
  assert.equal(floorLevel('-80'), -80)
  assert.equal(floorLevel(80), -80)
  const before = JSON.stringify(design)
  const auto = responsePlot(design, '', theme)
  assert.equal(auto.y[0], -100)
  assert.match(auto.note, /continues below −100 dB/)
  const floored = responsePlot(design, -80, theme)
  assert.equal(floored.y[0], -80)
  assert.match(floored.note, /Display floor −80 dB \(display only\)/)
  assert.equal(JSON.stringify(design), before)
  assert.equal(floored.shapes.length, 2)
})

const session = { column_names: ['t', 'x'], n_samples: 1000 }
const categories = [{ id: 'inspect', tabs: [{ id: 'timeseries' }] }]
const snapshot = preproc => settingsSnapshot(session, buildState({ activeCategory: 'inspect',
  activeTab: 'timeseries', signalCols: [1], focusChannel: 1, preproc }), 100, [])

test('settings that use a target are v2 and read back; others stay v1', () => {
  assert.equal(snapshot({ lpEnabled: true, lpCutoff: 30 }).format, 'DSPkit settings v1')
  const doc = snapshot(target)
  assert.equal(doc.format, 'DSPkit settings v2')
  const { next } = readSettings(JSON.stringify(doc), session, 0, 100, categories)
  assert.equal(next.preproc.lpMode, 'target')
  assert.equal(next.preproc.lpStop, 8)
})

test('bad target settings are rejected on import', () => {
  for (const bad of [{ lpMode: 'x' }, { lpFamily: 'bessel' }, { lpStop: 80 }, { lpPass: 'a' }]) {
    const doc = snapshot({ ...target, ...bad })
    doc.format = 'DSPkit settings v2'
    assert.throws(() => readSettings(JSON.stringify(doc), session, 0, 100, categories), Error,
      JSON.stringify(bad))
  }
})

test('the upsampling method survives export and import', () => {
  const doc = snapshot({ resampleEnabled: true, targetFs: 400, resampleMethod: 'linear' })
  const { next } = readSettings(JSON.stringify(doc), session, 0, 100, categories)
  assert.equal(next.preproc.resampleMethod, 'linear')
  const bad = snapshot({ resampleEnabled: true, targetFs: 400, resampleMethod: 'cubic' })
  assert.throws(() => readSettings(JSON.stringify(bad), session, 0, 100, categories))
})
