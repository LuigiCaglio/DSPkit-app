import test from 'node:test'
import assert from 'node:assert/strict'
import { channels, ordered } from '../../frontend/src/lib/channels.js'
import { buildPlot } from '../../frontend/src/lib/plotSpec.js'
import { T, timeseries } from './helpers.mjs'

test('restore unique channel IDs, reject stale or unsafe entries and append new channels', () => {
  const rows = channels(['t','a','b','c'], 0, [
    {i:0}, {i:7}, {i:2, group:' West ', label:'Bearing'}, {i:2}, {i:1, color:'red', label:'<b>'},
  ])
  assert.deepEqual(ordered(rows, [1,2,7,3]), [2,1,3])
  assert.equal(rows[0].group, 'West')
  assert.equal(rows[1].color + rows[1].label, '')
})

test('custom legend styles preserve source identities and sample data', () => {
  const data = timeseries(2, 64)
  const styles = new Map([['ch1',{label:'Bearing',color:'#abcdef'}]])
  const trace = buildPlot('timeseries',data,{T,styles}).traces[0]
  assert.equal(trace.name,'Bearing')
  assert.equal(trace.line.color,'#abcdef')
  assert.equal(data.signals[0].name,'ch1')
  assert.deepEqual(trace.y, data.signals[0].signal_raw)
})
