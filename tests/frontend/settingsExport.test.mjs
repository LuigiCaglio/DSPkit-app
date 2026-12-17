import test from 'node:test'
import assert from 'node:assert/strict'
import { settingsSnapshot } from '../../frontend/src/lib/settingsExport.js'
import { buildState } from '../../frontend/src/lib/sessionState.js'

test('settings snapshot excludes paths, session IDs and samples and freezes edits', () => {
  const session = {filename: 'private/folder/test.csv', source_path: 'private',
    session_id:'internal', preview:[98765], column_names:['time','x'], n_samples:100}
  const state = buildState({signalCols:[1], rateSource:'manual', params:{fft:{window:'hann'}}})
  const snap = settingsSnapshot(session,state,250,['mean removed'])
  state.params.fft.window = 'boxcar'
  assert.equal(snap.settings.params.fft.window,'hann')
  assert.equal(snap.recording.filename,'test.csv')
  assert.equal(snap.recording.sampleRateHz,250)
  assert.doesNotMatch(JSON.stringify(snap),/private|internal|98765/)
})
