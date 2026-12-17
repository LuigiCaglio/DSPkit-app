import test from 'node:test'
import assert from 'node:assert/strict'
import {inspectionPlot, measureText, spectralPoint, harmonicGuides} from '../../frontend/src/lib/measure.js'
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

test('spectral snapping uses actual bins on the selected trace and skips thinned views', () => {
  const point = {x:3,y:1,pointNumber:3,data:{x:[0,1,2,3,4,5],y:[0,0,4,1,7,0]}}
  assert.deepEqual(spectralPoint(point,true,true), {x:4,y:7,peak:true})
  assert.equal(spectralPoint(point,true,false).x,3)
  assert.equal(spectralPoint(point,false,true).x,3)
  assert.match(measureText([{name:'x',x:4,y:7}],'psd'), /0.25 s.*PSD 7/)
  assert.match(measureText([{name:'x',x:0,y:7}],'fft'), /DC/)
})

test('expected harmonics stop at the plot boundary and exclude DC', () => {
  const layout = {shapes:[],annotations:[]}
  harmonicGuides(layout,0,[0,100])
  harmonicGuides(layout,10,[25,45])
  assert.deepEqual(layout.annotations.map(a => a.x), [30,40])
})
