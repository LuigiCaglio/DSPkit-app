import test from 'node:test'
import assert from 'node:assert/strict'
import {readPins, visibleCategories} from '../../frontend/src/lib/navigation.js'

const base = ['overview','inspect','spectral','crossSignal','filtering']
const all = [...base,'timeFreq','decomposition','multiChannel','structural','statistics'].map(id=>({id}))
const bar = (pins,active) => visibleCategories(all,pins,active).map(c=>c.id)

test('everyday analyses remain visible and active extras are temporary', () => {
  assert.deepEqual(bar([], 'inspect'),base)
  assert.deepEqual(bar([], 'timeFreq'),[...base,'timeFreq'])
  assert.deepEqual(bar(['statistics'], 'structural'),[...base,'structural','statistics'])
  assert.deepEqual(bar(['statistics'], 'statistics'),[...base,'statistics'])
  assert.deepEqual(bar(['statistics'], 'inspect'),[...base,'statistics'])
})

test('stored pins ignore duplicates, retired categories and invalid preferences', () => {
  assert.deepEqual(readPins('["statistics","stats","overview","statistics"]',all),['statistics'])
  for (const raw of [null,'null','broken','{}']) assert.deepEqual(readPins(raw,all),[])
})
