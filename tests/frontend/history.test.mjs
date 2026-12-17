import test from 'node:test'
import assert from 'node:assert/strict'
import {historyOf, record, step} from '../../frontend/src/lib/history.js'

test('undo and redo preserve independent snapshots and branch on new edits',()=>{
  const p={lpEnabled:false,lpCutoff:10}
  let h=historyOf(p)
  p.lpEnabled=true
  h=record(h,p)
  assert.equal(record(h,p),h)
  p.lpCutoff=20
  h=step(record(h,p),true)
  assert.equal(h.current.lpCutoff,10)
  assert.equal(step(h,false).current.lpCutoff,20)
  assert.equal(step(h,true).current.lpEnabled,false)
  assert.equal(record(h,{...p,lpCutoff:30}).future.length,0)
})
