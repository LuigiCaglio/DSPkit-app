import test from 'node:test'
import assert from 'node:assert/strict'
import { completeGrid } from '../../frontend/src/lib/exportCheck.js'

test('CSV requires full results for each requested channel in order', () => {
  const a = { col: 0, data: {} }, b = { col: 1, data: {} }
  for (const cells of [null, [a], [b,a], [a,{col:1,error:'failed'}],
    [a,{col:1,data:{decimated:true}}]]) {
    assert.equal(completeGrid([a,b], cells), false)
  }
  assert.equal(completeGrid([a,b], [a,b]), true)
})
