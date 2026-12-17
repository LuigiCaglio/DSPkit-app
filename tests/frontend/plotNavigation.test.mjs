import test from 'node:test'
import assert from 'node:assert/strict'
import { zoomRange, visibleY } from '../../frontend/src/lib/plotNavigation.js'

test('wheel zoom preserves the point under the cursor and reversed directions', () => {
  assert.deepEqual(zoomRange([0,20],0.25,0.5),[2.5,12.5])
  assert.deepEqual(zoomRange([20,0],0.25,0.5),[17.5,7.5])
})

test('visible Y excludes transients outside the window, hidden traces, gaps and other axes', () => {
  const traces = [
    {x:[0,1,2,3], y:[1000,1,2,null]},
    {x:[2],y:[200],visible:'legendonly'},
    {x:[2],y:[-100],yaxis:'y2'},
  ]
  assert.deepEqual(visibleY(traces,'y',[1,3],false),[0.9299999999999999,2.07])
  assert.deepEqual(visibleY(traces,'y2',[1,3],false),[-105,-95])
  assert.equal(visibleY(traces,'y',[4,5],false),null)
})

test('log padding uses decades and skips nonpositive values', () => {
  assert.deepEqual(visibleY([{x:[0,1,2],y:[0,1,100]}],'y',[0,2],true),[-0.14,2.14])
})
