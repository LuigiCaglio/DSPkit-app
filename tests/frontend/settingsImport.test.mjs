import test from 'node:test'
import assert from 'node:assert/strict'
import { readSettings } from '../../frontend/src/lib/settingsImport.js'
import { applyState, buildState } from '../../frontend/src/lib/sessionState.js'
import { settingsSnapshot } from '../../frontend/src/lib/settingsExport.js'

const state = buildState({activeCategory:'inspect',activeTab:'timeseries',signalCols:[1],
  focusChannel:1, units:{1:'V'},preproc:{lpEnabled:true,lpCutoff:30}})
const doc = settingsSnapshot({column_names:['t','x']},state,100,[])
const read = (columns,rate=200) => readSettings(JSON.stringify(doc),{column_names:columns},0,
  rate,[{id:'inspect',tabs:[{id:'timeseries'}]}]).next
test('settings follow names across reordered channels',()=>{
  const s = read(['t','y','x'])
  assert.deepEqual(s.signalCols,[2])
  assert.equal(s.focusChannel,2)
  assert.equal(s.units[2],'V')
})
test('unmatched channels or invalid target bandwidth reject import',()=>{
  assert.throws(()=>read(['t','y']))
  assert.throws(()=>read(['t','x','x']))
  assert.throws(()=>read(['t','x'],50))
})
test('a saved resampling with no method keeps linear',()=>{
  const restore = preproc => {
    const old = {version:1,signalCols:[1],preproc}
    const saved = {...doc, settings:{...doc.settings, preproc}}
    return [applyState(old,{nColumns:2,timeCol:0}).preproc.resampleMethod,
      readSettings(JSON.stringify(saved),{column_names:['t','x']},0,100,
        [{id:'inspect',tabs:[{id:'timeseries'}]}]).next.preproc.resampleMethod]
  }
  assert.deepEqual(restore({resampleEnabled:true,targetFs:400}),['linear','linear'])
  assert.deepEqual(restore({resampleEnabled:true,targetFs:400,resampleMethod:'sinc'}),['sinc','sinc'])
  assert.deepEqual(restore({resampleEnabled:false}),['sinc','sinc'])
})
