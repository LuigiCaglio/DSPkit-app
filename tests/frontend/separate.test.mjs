import { test } from 'node:test'
import assert from 'node:assert/strict'
import { separatePlot } from '../../frontend/src/lib/measure.js'
import { yAxisKeys } from '../../frontend/src/lib/plotNavigation.js'

const spec = { layout: { xaxis: { title: 'Time [s]' }, yaxis: { type: 'linear' } },
  traces: ['a (raw)', 'a', 'b (raw)', 'b', 'c'].map(name => ({ name })) }

test('each channel gets its own panel, original and processed together', () => {
  const { layout, traces } = separatePlot(spec, ['a', 'b', 'c'])
  assert.deepEqual(yAxisKeys(layout), ['yaxis', 'yaxis2', 'yaxis3'])
  assert.deepEqual(traces.map(t => t.yaxis ?? 'y'), ['y', 'y', 'y2', 'y2', 'y3'])
  assert.equal(layout.xaxis.anchor, 'y3')
  const [a, b, c] = yAxisKeys(layout).map(k => layout[k].domain)
  assert.ok(a[1] === 1 && b[1] < a[0] && c[1] < b[0] && c[0] >= 0)
  assert.deepEqual(spec.layout.yaxis, { type: 'linear' })
})

test('one channel is left as it was', () => {
  assert.equal(separatePlot(spec, ['a']), spec)
})
