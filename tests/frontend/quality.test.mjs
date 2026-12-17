import test from 'node:test'
import assert from 'node:assert/strict'
import { timing, spectrumLimits } from '../../frontend/src/lib/quality.js'

test('dropout estimates exclude jitter, repeats, reversals and nulls', () => {
  const r = timing([0,1,2,4,5,8,9,10,11.3,12.3,12.3,11,null,15])
  assert.deepEqual([r.irregular,r.missing,r.repeated,r.reversed,r.invalid],[3,3,1,1,1])
  assert.equal(timing([0,.1,.2,.3,.4]).irregular,0)
})
test('late gap beyond preview is counted', () => {
  const r = timing(Array.from({length:6000},(_,i)=>i+(i>5500?1:0)))
  assert.equal(r.missing,1)
})
test('resampling changes Nyquist but preserves input record spacing', () => {
  assert.deepEqual(spectrumLimits(1000,4000,200),{nyquist:100,spacing:0.25,cutoff:80,up:false})
  assert.equal(spectrumLimits(1000,4000,2000).up,true)
  assert.equal(spectrumLimits(0,4000),null)
})
