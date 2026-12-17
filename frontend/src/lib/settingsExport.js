// Capture controls at click time, before waiting for the runtime versions.
// Never serialize the entire session (paths, preview rows and internal IDs).
export function settingsSnapshot(session, state, rate, steps) {
  const filename = (session.filename || 'recording').split(/[\\/]/).pop()
  return JSON.parse(JSON.stringify({
    format: 'DSPkit settings v1',
    capturedAt: new Date().toISOString(),
    scope: 'Current controls and remembered parameters. No samples or computed results.',
    recording: {
      filename,
      samples: session.n_samples,
      columns: session.column_names,
      columnIndexBase: 0,
      sampleRateHz: Number.isFinite(rate) && rate > 0 ? rate : null,
      rateSource: state.rateSource,
    },
    preprocessingSteps: steps,
    settings: state,
  }))
}

export async function runtimeVersions() {
  let versions = null
  try {
    const res = await fetch('/api/about', { signal: AbortSignal.timeout(3000) })
    if (res.ok) {
      const info = await res.json()
      versions = Object.fromEntries(Object.entries(info).filter(([key]) =>
        key.endsWith('_version') || key === 'runtime'))
    }
  } catch { /* An offline engine should not prevent saving the current controls. */ }
  return versions
}

export async function downloadSettings(snapshot) {
  const versions = await runtimeVersions()
  const text = JSON.stringify({ ...snapshot, versions }, null, 2)
  const link = document.createElement('a')
  link.download = snapshot.recording.filename.replace(/\.[^.]+$/, '') + '-settings.json'
  link.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}
