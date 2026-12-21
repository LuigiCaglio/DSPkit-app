import { applyState, defaultPreproc, savedMethod } from './sessionState.js'
import { ALL_CHANNELS } from './analyses.js'
import { FAMILIES } from './filterTarget.js'

export function readSettings(text, session, timeCol, rate, categories) {
  const doc = JSON.parse(text, (key, value) => {
    if (['__proto__','constructor','prototype'].includes(key) ||
        (typeof value === 'number' && !Number.isFinite(value))) throw Error('Invalid setting.')
    return value
  })
  const { recording: rec, settings: state } = doc
  if (!['DSPkit settings v1', 'DSPkit settings v2'].includes(doc.format) || !Array.isArray(rec?.columns) ||
      !Array.isArray(state?.signalCols) || !state.preproc ||
      !categories.some(c => c.id === state.activeCategory && c.tabs.some(t => t.id === state.activeTab)))
    throw Error('Choose a DSPkit settings JSON file.')
  const names = session.column_names
  function map(i) {
    const name = rec.columns[i]
    const j = names.indexOf(name)
    if (!Number.isInteger(i) || j < 0 || j === timeCol || names.lastIndexOf(name) !== j ||
        rec.columns.lastIndexOf(name) !== i || rec.columns.indexOf(name) !== i)
      throw Error('Missing or ambiguous channel: ' + name)
    return j
  }
  const cols = state.signalCols.map(map)
  const units = {}
  for (const i of state.signalCols) if (state.units?.[i]) units[map(i)] = state.units[i]
  const resolve = i => state.signalCols.includes(i) ? map(i) : undefined
  const p = { ...defaultPreproc(), ...savedMethod(state.preproc) }
  for (const [k,v] of Object.entries(state.preproc)) {
    if (!Object.hasOwn(p,k)) continue
    const ok = k === 'winUnit' ? ['time','samples'].includes(v)
      : k === 'resampleMethod' ? ['sinc','linear'].includes(v)
      : k.endsWith('Mode') ? ['cutoff','target'].includes(v)
      : k.endsWith('Family') ? FAMILIES.some(f => f[0] === v)
      : typeof p[k] === 'boolean' ? typeof v === 'boolean' : v == null || Number.isFinite(v)
    if (!ok) throw Error('Invalid preprocessing setting: ' + k)
    p[k] = v
  }
  if (![2,3,4,5,6,8].includes(p.hpOrder) || ![2,3,4,5,6,8].includes(p.lpOrder) ||
      ![null,0,1,2,3].includes(p.detrendOrder) || ![null,-2,-1,1,2].includes(p.calculusOrder) ||
      p.calculusTaper < 0 || p.calculusTaper > 0.2 || (p.notchEnabled && !(p.notchQ > 0)))
    throw Error('Invalid filter, detrend or calculus settings.')
  if (!(rate > 0)) throw Error('Set a valid sample rate first.')
  const cut = k => p[k + 'Enabled'] && p[k + 'Mode'] === 'cutoff'
  const target = k => p[k + 'Enabled'] && p[k + 'Mode'] === 'target'
  for (const [enabled, hz] of [[cut('hp'),p.hpCutoff],[cut('lp'),p.lpCutoff],
      [target('hp'),p.hpPass],[target('hp'),p.hpStop],[target('lp'),p.lpPass],[target('lp'),p.lpStop],
      [p.notchEnabled,p.notchFreq],[p.calculusEnabled,p.calculusHp],[p.calculusEnabled,p.calculusLp]]) {
    if (enabled && hz != null && (hz < 0 || hz >= rate/2))
      throw Error('A filter frequency is outside the recording bandwidth.')
  }
  if (p.windowEnabled) {
    const length = session.n_samples / (p.winUnit === 'time' ? rate : 1)
    if ((p.winStart ?? 0) < 0 || (p.winStart ?? 0) >= (p.winEnd ?? length) ||
        (p.winEnd ?? length) > length) throw Error('Trim range does not fit this recording.')
  }
  if (p.resampleEnabled && p.targetFs != null && (p.targetFs <= 0 ||
      p.targetFs / rate * session.n_samples > 10000000))
    throw Error('Check the resampling rate and output length.')
  const next = applyState({...state, preproc:p, units, signalCols:cols,
    focusChannel: state.focusChannel === ALL_CHANNELS ? ALL_CHANNELS : resolve(state.focusChannel),
    pairX:resolve(state.pairX), pairY:resolve(state.pairY)}, {nColumns:names.length,timeCol})
  if (!next) throw Error('Incompatible settings or empty selection.')
  return {next, sourceRate:rec.sampleRateHz}
}
