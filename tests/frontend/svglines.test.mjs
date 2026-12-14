// Lines are SVG at every length: Plotly's WebGL lines (scattergl) and 3-D
// traces bring in packages under licenses other than MIT, BSD and Apache.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { buildPlot, lineType } from '../../frontend/src/lib/plotSpec.js'
import { T, timeseries } from './helpers.mjs'

test('a long time series is drawn as SVG, in a full chart and in a grid cell', () => {
  assert.equal(lineType(1e6), 'scatter')
  const long = buildPlot('timeseries', timeseries(20, 1000), { T, colors: T.series })
  assert.ok(long.traces.every(tr => tr.type === 'scatter'))
  const cell = buildPlot('timeseries', timeseries(20, 1000), { T, colors: T.series, cell: true })
  assert.ok(cell.traces.every(tr => tr.type === 'scatter'))
})

test('the Plotly build registers no WebGL or 3-D trace', () => {
  const src = readFileSync(new URL('../../frontend/src/lib/plotly.js', import.meta.url), 'utf8')
  for (const t of ['scattergl', 'surface', 'scatter3d', 'mesh3d', 'heatmapgl', 'contourgl']) {
    assert.ok(!src.includes(`plotly.js/lib/${t}'`), `${t} is registered`)
  }
})
