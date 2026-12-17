import test from 'node:test'
import assert from 'node:assert/strict'
import { readSettings } from '../../frontend/src/lib/settingsImport.js'
import { buildState } from '../../frontend/src/lib/sessionState.js'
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
