import test from 'node:test'
import assert from 'node:assert/strict'
import {inspectionPlot, measureText} from '../../frontend/src/lib/measure.js'
test('split uses one x axis and keeps base plot and original annotations intact',()=>{
  const base={traces:[{name:'a (raw)',line:{dash:'dot'}},{name:'a'}],layout:{annotations:[{}]}}
  const out=inspectionPlot(base,true,[{x:2}])
  assert.equal(out.traces[0].yaxis,'y2')
  assert.equal(out.layout.yaxis2.anchor,'x')
  assert.equal(out.layout.annotations.length,2)
  assert.equal(base.layout.annotations.length,1)
  assert.equal(base.traces[0].yaxis,undefined)
})
test('measurements never subtract values from different traces',()=>{
  const a={name:'a',curve:1,x:4,y:10}, b={...a,x:2,y:7}
  assert.match(measureText([a,b],'fft'),/Distance 2 Hz.*Y change -3/)
  assert.doesNotMatch(measureText([a,{...b,curve:2}],'timeseries'),/Y change/)
})
