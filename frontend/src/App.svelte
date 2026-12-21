<script>
  import AnalysisNav from './lib/AnalysisNav.svelte'
  import { historyOf, record, step } from './lib/history.js'
  import { readSettings } from './lib/settingsImport.js'
  let settingsInput = $state(null)
  let importNotice = $state('')
  let settingsRevision = $state(0)

  async function loadSettings(event) {
    const file = event.currentTarget.files[0]
    event.currentTarget.value = ''
    if (!file) return
    const record = session
    try {
      if (file.size > 2000000) throw Error('Settings file exceeds 2 MB.')
      const text = await file.text()
      if (record !== session) return
      const { next, sourceRate } = readSettings(text, session, timeCol, effectiveFs, CATEGORIES)
      const rateNote = sourceRate === effectiveFs ? '' : ' Saved rate ' + sourceRate + ' Hz.'
      if (!confirm('Apply ' + next.activeTab + ' settings to ' + next.signalCols.length +
          ' channels? This replaces the selection, units, preprocessing and analysis settings.' +
          rateNote + ' This recording keeps its layout and ' + effectiveFs + ' Hz sample rate.')) return
      beginRun()
      lastRun = null
      loading = false
      restoreControls(next)
      settingsRevision++
      importNotice = 'Settings applied. Recording timing preserved.'
      await afterLoad()
    } catch (e) {
      importNotice = e instanceof SyntaxError ? 'Invalid settings JSON.' : e.message
    }
  }
  import { settingsSnapshot, downloadSettings } from './lib/settingsExport.js'
  import DataQuality from './lib/DataQuality.svelte'
  import DspkitLogo        from './lib/DspkitLogo.svelte'
  import AboutDialog       from './lib/AboutDialog.svelte'
  import FileUpload        from './lib/FileUpload.svelte'
  import AnalysisPanel     from './lib/AnalysisPanel.svelte'
  import PlotPanel         from './lib/PlotPanel.svelte'
  import PreprocessPanel   from './lib/PreprocessPanel.svelte'
  import RightSidebar      from './lib/RightSidebar.svelte'
  import ChannelSelect     from './lib/ChannelSelect.svelte'
  import { ALL_CHANNELS } from './lib/analyses.js'
  import { exportParams, importParams, resetParams } from './lib/paramStore.svelte.js'
  import { applyState, buildState, debounce, defaultPreproc } from './lib/sessionState.js'
  import { describeRejection, initialRate } from './lib/detect.js'
  import { resolveUnits, sanitizeUnits } from './lib/units.js'
  import { costPlan, surfaceOf, transformById, surfaceLimits } from './lib/explorer.js'

  // ── session ────────────────────────────────────────────────────────────────
  // The file is uploaded and parsed once; every analysis call then refers to it
  // by session_id rather than re-sending the whole file.
  let file        = $state(null)
  let session     = $state(null)   // response from /api/session/create
  let parseError  = $state(null)
  let parsing     = $state(false)
  let sourcePath  = $state(null)   // where the file lives, when it was opened by path
  let restored    = $state(false)  // this session came back with its settings

  // Suppresses the save effect while a restore is being applied, so the blob
  // being read isn't immediately overwritten by the defaults it replaces.
  let restoring   = $state(false)

  // ── layout (auto-detected, user-overridable) ───────────────────────────────
  let orientation = $state('columns')
  let headerRow   = $state(-1)
  let timeCol     = $state(-1)
  let rateSource = $state('assumed')
  let fsManual    = $state(1000)
  let fileView = $state(false)
  let reviewQuality = $state(false)

  function switchPane(event) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    fileView = event.key === 'End' || (event.key !== 'Home' && !fileView)
    document.getElementById(fileView ? 'file-tab' : 'signal-tab').focus()
  }

  let layoutOpen  = $state(false)   // the override panel stays shut unless needed
  let aboutOpen   = $state(false)

  let isMat = $derived(session?.detected?.format === 'mat')
  const MAT_ROLES = { data: 'Data', fs: 'Sample rate', channel_names: 'Channel names', t0: 'Start time' }

  // ── channel selection ──────────────────────────────────────────────────────
  // signalCols is the single source of truth. focusChannel and pairX/pairY are
  // views onto it for analyses that take fewer channels than are selected; they
  // are surfaced in the controls strip next to the plot, never only in a
  // sidebar, so a result always states which channel it came from.
  let signalCols   = $state([])
  let focusChannel = $state(0)             // index, or ALL_CHANNELS for a grid
  let pairX        = $state(0)
  let pairY        = $state(1)
  // Declared physical unit per column index. Display only — nothing is
  // converted, because the numbers in the file are already in whatever the
  // user says they are in.
  let channelUnits = $state({})

  // ── preprocessing state ────────────────────────────────────────────────────
  let configured = $state(defaultPreproc())
  let bypass = $state(false)
  let preproc = $derived(bypass ? defaultPreproc() : configured)
  let edits = $state.raw(historyOf(defaultPreproc()))

  function resetChain(settings) {
    configured = settings
    edits = historyOf(settings)
    bypass = false
  }

  function commitChain(run = true) {
    edits = record(edits, configured)
    if (run) rerunActive()
  }

  function moveChain(undo) {
    edits = step(edits, undo)
    configured = { ...edits.current }
    bypass = false
    rerunActive()
  }

  function toggleBypass() {
    bypass = !bypass
    rerunActive()
  }

  // ── preview expand ─────────────────────────────────────────────────────────
  let previewExpanded = $state(false)
  const PREVIEW_DEFAULT = 5

  // ── navigation state ───────────────────────────────────────────────────────
  let activeCategory = $state('inspect')
  let splitView = $state(false)
  let separate = $state(false)
  let activeTab = $state('timeseries')
  let plotData  = $state(null)
  let plotError = $state(null)
  let loading   = $state(false)

  // ── FDD: singular vectors at frequencies the user picks ───────────────────
  // Kept apart from plotData so asking for a shape never replaces the plot the
  // frequency was picked off.
  let fddPicks   = $state([])      // frequencies [Hz], in the order chosen
  let fddVectors = $state(null)    // response from /api/fdd/vectors
  let fddNVec    = $state(2)   // singular vectors per picked frequency; 1..12 in the toolbar
  let fddBusy    = $state(false)
  let fddError   = $state(null)

  // A new file or a different analysis makes the old picks meaningless.
  $effect(() => { const _ = session, __ = activeTab; fddPicks = []; fddVectors = null; fddError = null })

  function fddPick(freq) {
    if (freq == null) return
    // Clicking the same peak twice should not queue it twice; a bin's width is
    // the natural tolerance for "the same frequency".
    const tol = fddVectors?.df ?? 0.5
    if (fddPicks.some(f => Math.abs(f - freq) < tol)) return
    fddPicks = [...fddPicks, freq].sort((a, b) => a - b)
  }
  const fddUnpick = (i) => { fddPicks = fddPicks.filter((_, j) => j !== i) }
  const fddClear  = () => { fddPicks = []; fddVectors = null; fddError = null }

  async function runFddVectors() {
    if (!session || fddPicks.length === 0) return
    fddBusy = true
    fddError = null
    const { data, error } = await post('/api/fdd/vectors', {
      freqs_wanted: JSON.stringify(fddPicks),
      n_vectors: fddNVec,
    })
    if (error) { fddError = error; fddVectors = null }
    else fddVectors = data
    fddBusy = false
  }

  // ── right sidebar ──────────────────────────────────────────────────────────
  let rightOpen = $state(false)

  // ── category → sub-tabs mapping ────────────────────────────────────────────
  const CATEGORIES = [
    { id: 'overview',      label: 'Overview',      tabs: [
      { id: 'overview', label: 'Overview' },
    ]},
    { id: 'inspect',       label: 'Inspect',       tabs: [
      { id: 'timeseries', label: 'Time series' },
      { id: 'datatable', label: 'Data table' },
    ]},
    { id: 'spectral',      label: 'Spectral',      tabs: [
      { id: 'fft', label: 'FFT' }, { id: 'psd', label: 'PSD' },
      { id: 'peaks', label: 'Peaks' }, { id: 'autocorrelation', label: 'Autocorrelation' },
    ]},
    { id: 'crossSignal',   label: 'Cross-Signal',  tabs: [
      { id: 'cross_correlation', label: 'Cross-corr' },
      { id: 'csd', label: 'CSD' },
      { id: 'coherence', label: 'Coherence' },
      { id: 'mutual_info', label: 'Mutual information' },
      { id: 'frf', label: 'FRF' },
    ]},
    { id: 'filtering',     label: 'Filtering',     tabs: [{ id: 'filter', label: 'Filter' }] },
    { id: 'timeFreq',      label: 'Time-Freq',     tabs: [
      { id: 'explorer', label: 'Explorer' },
      { id: 'stft', label: 'STFT' }, { id: 'cwt', label: 'CWT' },
      { id: 'wvd', label: 'WVD' }, { id: 'spwvd', label: 'SPWVD' },
    ]},
    { id: 'decomposition', label: 'Decomposition', tabs: [
      { id: 'instantaneous', label: 'Instantaneous' },
      { id: 'emd', label: 'EMD' }, { id: 'hht', label: 'HHT' },
      { id: 'envelope', label: 'Envelope spectrum' },
    ]},
    { id: 'multiChannel',  label: 'Multi-Ch',      tabs: [
      { id: 'multisensor', label: 'Multi-Sensor' },
      { id: 'predictability', label: 'Coherence (conditioned)' },
      { id: 'fdd', label: 'FDD' },
    ]},
    { id: 'structural',    label: 'Structural',    tabs: [
      { id: 'response_spectrum', label: 'Response spectrum' },
      { id: 'log_decrement', label: 'Log decrement' },
      { id: 'random_decrement', label: 'Random decrement' },
    ]},
    { id: 'statistics',    label: 'Statistics',     tabs: [
      { id: 'statistics', label: 'Distributions' },
      { id: 'indicators', label: 'Windowed statistics' },
    ]},
  ]

  // ── derived ────────────────────────────────────────────────────────────────
  // A restored or path-opened session has no File object behind it, so "has a
  // file" has to mean the session, not the upload that may never have happened.
  let hasFile     = $derived(file !== null || session !== null)
  let hasParsed   = $derived(session !== null)
  let nSignals    = $derived(session ? session.column_names.length - (timeCol >= 0 ? 1 : 0) : 0)
  let effectiveFs = $derived(session?.fs ?? fsManual)
  import { isTarget, preprocSpec, requestDesign, stepOn, stepParams, stepText } from './lib/filterTarget.js'
  import { channels, ordered } from './lib/channels.js'
  let rows = $state([])
  let annotations = $state([])
  let styles = $derived(new Map(rows.map(row => [session?.column_names[row.i], row])))
  let columnNames = $derived((session?.column_names ?? []).map(name => styles.get(name)?.label || name))

  // "Dual" now means two channels are actually *selected*, not merely present —
  // a pairwise analysis needs two things to pair.
  let dualSignal  = $derived(signalCols.length >= 2)

  const channelName = (i) => columnNames[i] ?? `Ch ${i}`

  // Resolved once here rather than in the charts, so plotSpec never has to know
  // what a column index is. Recomputes when the selection, the focus channel or
  // any declared unit changes.
  let plotUnits = $derived(resolveUnits(
    channelUnits, signalCols, { x: pairX, y: pairY }, columnNames, focusChannel))

  /**
   * What preprocessing every result on screen has been through. A high-pass
   * silently shifts PSD levels, FDD peaks and damping estimates, so this is
   * shown in the plot toolbar next to the result rather than only in the
   * sidebar that set it. The conditions mirror buildPreprocUrl exactly, so the
   * chip states what was actually sent, not what the panel merely has toggled.
   */
  let preprocSummary = $derived.by(() => {
    const bits = []
    if (preproc.windowEnabled) {
      const s = preproc.winStart, e = preproc.winEnd
      const has = (v) => v !== null && v !== undefined && v !== ''
      if (has(s) || has(e)) {
        bits.push(`window ${has(s) ? s : 'start'}–${has(e) ? e : 'end'} ${preproc.winUnit}`)
      }
    }
    if (preproc.detrendEnabled && preproc.detrendOrder != null) {
      const DT = ['mean removed', 'linear detrend', 'quadratic detrend', 'cubic detrend']
      bits.push(DT[preproc.detrendOrder] ?? `detrend order ${preproc.detrendOrder}`)
    }
    if (preproc.notchEnabled && preproc.notchFreq) {
      bits.push(`notch ${preproc.notchFreq} Hz (Q ${preproc.notchQ})`)
    }
    for (const [step, name] of [['hp', 'high-pass'], ['lp', 'low-pass']]) {
      if (!stepOn(preproc, step)) continue
      bits.push(isTarget(preproc, step)
        ? stepText(preproc, step, preprocDesigns[step])
        : `${name} ${preproc[step + 'Cutoff']} Hz (order ${preproc[step + 'Order']})`)
    }
    if ((stepOn(preproc, 'hp') || stepOn(preproc, 'lp') || (preproc.notchEnabled && preproc.notchFreq)) && !preproc.zeroPhase) {
      bits.push('causal')
    }
    if (preproc.calculusEnabled && preproc.calculusOrder) {
      const n = Math.abs(preproc.calculusOrder)
      const verb = preproc.calculusOrder < 0
        ? (n === 1 ? 'integrated' : `integrated ${n}x`)
        : (n === 1 ? 'differentiated' : `differentiated ${n}x`)
      const band = [
        preproc.calculusHp ? `hp ${preproc.calculusHp} Hz` : null,
        preproc.calculusLp ? `lp ${preproc.calculusLp} Hz` : null,
      ].filter(Boolean).join(', ')
      const extras = [band, preproc.calculusTaper
        ? `${(preproc.calculusTaper * 100).toFixed(1)}% edge taper` : null].filter(Boolean).join(', ')
      bits.push(extras ? `${verb} (${extras})` : verb)
    }
    if (preproc.resampleEnabled && preproc.targetFs && Math.abs(preproc.targetFs - effectiveFs) > 0.01) {
      const down = preproc.targetFs < (session?.fs ?? fsManual)
      bits.push(`resampled to ${preproc.targetFs} Hz` +
        (down ? ` (anti-alias low-pass ${+(0.4 * preproc.targetFs).toFixed(2)} Hz)`
          : preproc.resampleMethod === 'linear' ? ' (linear)'
          : unevenTimes ? ' (linear: uneven timestamps)' : ' (band-limited)'))
    }
    return bits
  })

  /** The pass band currently in force, for shading the rejected parts of a PSD. */
  let filterBand = $derived({
    hp: stepOn(preproc, 'hp') ? Number(isTarget(preproc, 'hp') ? preproc.hpPass : preproc.hpCutoff) : null,
    lp: stepOn(preproc, 'lp') ? Number(isTarget(preproc, 'lp') ? preproc.lpPass : preproc.lpCutoff) : null,
  })

  // Band-limited upsampling needs evenly spaced timestamps; the backend uses
  // linear otherwise, and the sidebar and chips have to say so.
  let unevenTimes = $state(false)
  let timingRequest = $derived(JSON.stringify(
    session && preproc.resampleEnabled && preproc.targetFs > effectiveFs && timeCol >= 0
      ? [session.session_id, orientation, headerRow, timeCol,
         preproc.windowEnabled ? [preproc.winStart, preproc.winEnd, preproc.winUnit] : null]
      : null))
  $effect(() => {
    const request = JSON.parse(timingRequest)
    unevenTimes = false
    if (!request) return
    const [session_id, orientation_, header_row, time_col, trim] = request
    const fd = new FormData()
    for (const [k, v] of Object.entries({ session_id, orientation: orientation_, header_row, time_col }))
      fd.append(k, String(v))
    const q = new URLSearchParams()
    if (trim) {
      const [start, end, unit] = trim
      if (start !== null && start !== '') q.set('win_start', start)
      if (end !== null && end !== '') q.set('win_end', end)
      q.set('win_unit', unit)
    }
    const controller = new AbortController()
    fetch('/api/signal/timing?' + q, { method: 'POST', body: fd, signal: controller.signal })
      .then(r => r.ok ? r.json() : null)
      .then(d => { unevenTimes = d?.evenly_spaced === false }).catch(() => {})
    return () => controller.abort()
  })

  // Order and achieved attenuation of the steps designed from a target, for the
  // toolbar chips and reports.
  let preprocDesigns = $state({ hp: null, lp: null })
  // A string, so designs are requested only when something in them changes.
  let designRequests = $derived(JSON.stringify([effectiveFs, ['hp', 'lp'].map(step =>
    stepOn(preproc, step) && isTarget(preproc, step) ? preprocSpec(preproc, step) : null)]))
  $effect(() => {
    const [rate, specs] = JSON.parse(designRequests)
    preprocDesigns = { hp: null, lp: null }
    if (!rate) return
    const controller = new AbortController()
    ;['hp', 'lp'].forEach((step, i) => {
      if (!specs[i]) return
      requestDesign(specs[i], rate, controller.signal)
        .then(r => { preprocDesigns[step] = r.design ?? null }).catch(() => {})
    })
    return () => controller.abort()
  })

  /**
   * The filter's own magnitude response, to draw over the spectrum.
   *
   * Computed on the backend with the same scipy calls dspkit uses, so it is the
   * filter that actually runs — including the squaring that zero-phase implies.
   * Reimplementing the design in JS would risk drawing a curve that disagrees
   * with the data underneath it.
   */
  let filterResponse = $state(null)

  $effect(() => {
    const on = preproc.hpEnabled || preproc.lpEnabled || preproc.notchEnabled
    const fsNow = effectiveFs
    if (!on || !fsNow) { filterResponse = null; return }

    const fd = new FormData()
    fd.append('fs', String(fsNow))
    for (const step of ['hp', 'lp']) {
      if (!stepOn(preproc, step)) continue
      if (isTarget(preproc, step)) {
        for (const [k, v] of Object.entries(stepParams(preproc, step))) fd.append(k, String(v))
      } else {
        fd.append(step + '_cutoff', String(preproc[step + 'Cutoff']))
        fd.append(step + '_order', String(preproc[step + 'Order']))
      }
    }
    if (preproc.notchEnabled && preproc.notchFreq) {
      fd.append('notch_freq', String(preproc.notchFreq))
      fd.append('notch_q', String(preproc.notchQ))
    }
    fd.append('zero_phase', String(preproc.zeroPhase))

    let stale = false
    fetch('/api/filter/response', { method: 'POST', body: fd })
      .then(r => r.ok ? r.json() : null)
      .then(d => { if (!stale) filterResponse = d?.applied ? d : null })
      .catch(() => { if (!stale) filterResponse = null })
    return () => { stale = true }
  })

  /**
   * Set the filter from a frequency range picked on the PSD.
   *
   * Choosing a cutoff means looking at the spectrum, finding the noise and
   * cutting there — so the cutoff should be settable from the spectrum rather
   * than read off by eye and retyped in another tab. A band-pass is just the
   * high-pass and low-pass together, which is how preprocessing already
   * represents it.
   */
  function setFilterFromRange(kind, lo, hi) {
    bypass = false
    const round = (v) => Number(v.toPrecision(4))
    if (kind === 'highpass' || kind === 'bandpass') {
      configured.hpCutoff = round(Math.max(lo, 0))
      configured.hpMode = 'cutoff'
      configured.hpEnabled = true
    }
    if (kind === 'lowpass' || kind === 'bandpass') {
      configured.lpCutoff = round(hi)
      configured.lpMode = 'cutoff'
      configured.lpEnabled = true
    }
    commitChain()
  }

  function analyseRange([start, end]) {
    if (bypass || start < 0 || end > session.n_samples || end - start < 2) return
    configured = { ...configured, windowEnabled:true, winUnit:'samples', winStart:start, winEnd:end }
    commitChain()
  }

  function clearFilter() {
    bypass = false
    configured.hpEnabled = false
    configured.lpEnabled = false
    commitChain()
  }

  /**
   * Recompute whatever is on screen, so a new cutoff shows immediately.
   *
   * Replays the last request rather than remounting the control to re-fire its
   * auto-run: the remount blanked activeTab for a tick, which downstream reads
   * as a tab change and threw away the band the user had just picked.
   */
  function rerunActive() {
    clearTimeout(viewTimer)
    viewFetching = false
    if (!lastRun) return
    const { kind, endpoint, extra, ref } = lastRun
    if (kind === 'explorer') runExplorer(lastRun.transform, extra)
    else if (kind === 'overview') runOverview()
    else if (kind === 'overlay') runPairOverlay(endpoint, extra, ref)
    else                         runAnalysis(endpoint, extra)
  }

  let currentCategory = $derived(CATEGORIES.find(c => c.id === activeCategory))

  // Keep the derived picks pointing at channels that are still selected.
  $effect(() => {
    const sel = signalCols
    if (sel.length === 0) return
    if (focusChannel !== ALL_CHANNELS && !sel.includes(focusChannel)) focusChannel = sel[0]
    if (!sel.includes(pairX)) pairX = sel[0]
    if (!sel.includes(pairY)) pairY = sel[1] ?? sel[0]
  })

  /** Plain-language summary of what the loader worked out on its own. */
  let detectSummary = $derived.by(() => {
    if (!session?.detected) return null
    const d = session.detected
    const bits = []
    bits.push(d.header_row >= 0 ? `header on row ${d.header_row + 1}` : 'no header row')
    bits.push(d.time_col >= 0 && session.column_names[d.time_col]
      ? `time in "${session.column_names[d.time_col]}"`
      : 'no time column')
    if (session.fs) {
      // A rate read from a preamble line ("dt:", "fs =") says where it came from.
      const src = d.time_col < 0 && d.fs_source ? ` (from ${d.fs_source})` : ''
      bits.push(`fs ${session.fs.toFixed(2)} Hz${src}`)
    }
    if (d.orientation === 'rows') bits.push('rows = signals')
    return bits.join(' · ')
  })

  /**
   * Why a time column was refused, when one nearly qualified.
   *
   * Only shown while no time column is in use — once one is picked by hand the
   * explanation is spent. Suppressed for a rejection the user has overridden.
   */
  let detectRejection = $derived.by(() => {
    if (!session?.detected || timeCol >= 0) return null
    return describeRejection(session.detected.time_col_rejected, session.column_names)
  })

  function selectCategory(catId) {
    activeCategory = catId
    const cat = CATEGORIES.find(c => c.id === catId)
    // Every category is reachable with a single channel. The four genuinely
    // between-sensor analyses (multi-sensor, FDD, covariance, Mahalanobis) say
    // so in their own panel rather than presenting a dead disabled tab.
    if (cat && cat.tabs.length > 0) switchTab(cat.tabs[0].id)
    // Overview is a summary, not a form — coming back to it should re-run it.
    if (catId === 'overview') runOverview()
  }

  // ── helpers ────────────────────────────────────────────────────────────────
  function buildFormData(extraFields = {}, override = null) {
    const fd = new FormData()
    // `override` swaps the five fields that identify *which* record is being
    // analysed, leaving everything else — including the preprocessing in the
    // query string — untouched. That is what lets the same request be aimed at
    // a second dataset without duplicating the request builder.
    const base = {
      session_id: session.session_id,
      orientation,
      header_row: String(headerRow),
      time_col: String(timeCol),
      fs: String(effectiveFs),
      signal_cols: JSON.stringify(signalCols.map(Number)),
      ...(override ?? {}),
    }
    for (const [k, v] of Object.entries(base)) fd.append(k, String(v))
    for (const [k, v] of Object.entries(extraFields)) {
      if (v !== null && v !== undefined) fd.append(k, String(v))
    }
    return fd
  }

  function buildPreprocUrl(endpoint) {
    const p = new URLSearchParams()
    if (preproc.windowEnabled) {
      if (preproc.winStart !== null && preproc.winStart !== '') p.set('win_start', preproc.winStart)
      if (preproc.winEnd   !== null && preproc.winEnd   !== '') p.set('win_end',   preproc.winEnd)
      p.set('win_unit', preproc.winUnit)
    }
    if (preproc.detrendEnabled && preproc.detrendOrder !== null) {
      p.set('detrend_order', preproc.detrendOrder)
    }
    for (const step of ['hp', 'lp']) {
      if (!stepOn(preproc, step)) continue
      if (isTarget(preproc, step)) {
        for (const [k, v] of Object.entries(stepParams(preproc, step))) p.set(k, v)
      } else {
        p.set(step + '_cutoff', preproc[step + 'Cutoff'])
        p.set(step + '_order', preproc[step + 'Order'])
      }
    }
    if (preproc.notchEnabled && preproc.notchFreq) {
      p.set('notch_freq', preproc.notchFreq)
      p.set('notch_q', preproc.notchQ)
    }
    // Only worth sending when a filter is actually on.
    if (preproc.hpEnabled || preproc.lpEnabled || preproc.notchEnabled) {
      p.set('zero_phase', String(preproc.zeroPhase))
    }
    if (preproc.calculusEnabled && preproc.calculusOrder) {
      p.set('calculus_order', preproc.calculusOrder)
      if (preproc.calculusHp) p.set('calculus_hp', preproc.calculusHp)
      if (preproc.calculusLp) p.set('calculus_lp', preproc.calculusLp)
      if (preproc.calculusTaper) p.set('calculus_taper', preproc.calculusTaper)
    }
    if (preproc.resampleEnabled && preproc.targetFs) {
      p.set('target_fs', preproc.targetFs)
      if (preproc.resampleMethod === 'linear') p.set('resample_method', 'linear')
    }
    const qs = p.toString()
    return qs ? `${endpoint}?${qs}` : endpoint
  }

  /** Default the signal selection to every non-time column. */
  function applySessionDefaults(names, tCol) {
    const nonTime = names.map((_, i) => i).filter(i => i !== tCol)
    // A different record's units are not this record's; start blank rather than
    // carry the last file's over.
    rows = channels(names,tCol,[])
    channelUnits = {}
    signalCols   = nonTime
    focusChannel = nonTime[0] ?? 0
    pairX        = nonTime[0] ?? 0
    pairY        = nonTime[1] ?? pairX
  }

  // ── restore ────────────────────────────────────────────────────────────────
  //
  // Everything below exists so that opening the app, or reopening a file,
  // resumes rather than restarts. The settings are stored per session on the
  // backend, because the channels and cutoffs that suit one record are usually
  // wrong for the next — restoring them globally would be worse than not
  // restoring them at all.

  let unsaved = $state(false)
  function recordingState(chain) {
    return { ...currentSettings(chain), rows, annotations }
  }
  const saveState = debounce((sid, blob) => {
    const body = JSON.stringify(blob)
    fetch(`/api/session/${sid}/state`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      keepalive: body.length < 15000, body,
    }).then(response => {
      if (session?.session_id === sid) unsaved = !response.ok
    }).catch(() => { if (session?.session_id === sid) unsaved = true })
  }, 700)

  function restoreControls(saved) {
    signalCols   = ordered(rows, saved.signalCols)
    channelUnits = saved.units ?? {}
    focusChannel = saved.focusChannel
    pairX        = saved.pairX
    pairY        = saved.pairY
    resetChain(saved.preproc)

    resetParams()
    importParams(saved.params)
    activeCategory = saved.activeCategory ?? 'overview'
    activeTab      = saved.activeTab ?? 'overview'
  }

  function currentSettings(chain = preproc) {
    return buildState({
      orientation, headerRow, timeCol, fsManual, rateSource,
      signalCols, focusChannel, pairX, pairY,
      units: channelUnits,
      preproc: chain, activeCategory, activeTab,
      params: exportParams(),
    })
  }

  $effect(() => {
    if (!session || restoring) return
    saveState(session.session_id, recordingState(configured))
  })

  /**
   * Take on a session response, restoring its saved settings when it has any.
   *
   * The one place session state is adopted, so upload, open-by-path and reopen
   * cannot drift apart. Anything the saved blob doesn't cover — or that no
   * longer fits the file — falls back to the same defaults a fresh load gets.
   */
  function adoptSession(data) {
    clearTimeout(viewTimer)
    beginRun()
    lastRun = null
    loading = false
    viewFetching = false
    fileView = false
    splitView = false
    saveState.flush()
    unsaved = false
    importNotice = ''
    restoring = true
    session     = data
    rememberTabSession(data.session_id)
    orientation = data.orientation
    headerRow   = data.header_row
    timeCol     = data.time_col
    sourcePath  = data.source_path ?? null
    const saved = applyState(data.ui, {
      nColumns: data.n_columns,
      timeCol: data.time_col,
    })
    const rate = initialRate(data, saved)
    fsManual = rate.hz
    rateSource = rate.source
    restored = saved !== null

    annotations = Array.isArray(data.ui?.annotations) ? data.ui.annotations.filter(a =>
      typeof a?.text === 'string' && typeof a.context === 'string') : []
    if (saved) {
      rows = channels(data.column_names,data.time_col,data.ui?.rows)
      restoreControls(saved)
    } else {
      applySessionDefaults(data.column_names, data.time_col)
      resetChain(defaultPreproc())
      resetParams()
      activeCategory = 'overview'
      activeTab      = 'overview'
    }
    // Let the assignments settle before the save effect starts watching, or the
    // first run would immediately write back what was just read.
    queueMicrotask(() => { restoring = false })
  }

  /** Shared tail of every load: show the data instead of an empty canvas. */
  async function afterLoad() {
    plotData = null
    plotError = null
    if (activeTab === 'overview') await runOverview()
  }

  /** Upload once; the backend detects layout and hands back a session. */
  async function createSession(f) {
    parsing = true
    parseError = null
    session = null
    const fd = new FormData()
    fd.append('file', f)
    try {
      const res  = await fetch('/api/session/create', { method: 'POST', body: fd })
      const data = await res.json()
      if (!res.ok) { parseError = data.detail; return }
      adoptSession(data)
    } catch (e) {
      parseError = e.message
      return
    } finally {
      parsing = false
    }
    await afterLoad()
  }

  /** Open a file already on this machine — no upload, and settings come back. */
  async function openPath(path) {
    parsing = true
    parseError = null
    const fd = new FormData()
    fd.append('path', path)
    try {
      const res  = await fetch('/api/session/open', { method: 'POST', body: fd })
      const data = await res.json()
      if (!res.ok) { parseError = data.detail; return false }
      file = null
      adoptSession(data)
    } catch (e) {
      parseError = e.message
      return false
    } finally {
      parsing = false
    }
    await afterLoad()
    return true
  }

  /** Reopen a session by id, the way the recent-files list and launch do. */
  async function openSession(sessionId) {
    parsing = true
    parseError = null
    try {
      const res  = await fetch(`/api/session/${sessionId}`)
      const data = await res.json()
      if (!res.ok) { parseError = data.detail; return false }
      file = null
      adoptSession(data)
    } catch (e) {
      parseError = e.message
      return false
    } finally {
      parsing = false
    }
    await afterLoad()
    return true
  }

  /**
   * Decide what to show on launch.
   *
   * A file named on the command line wins — that is an explicit request. Failing
   * that, the last session comes back, which is what makes reopening the app
   * feel like it was never closed. A failure here is silent on purpose: it
   * leaves the normal empty state, which is exactly what the user would have
   * seen before any of this existed.
   */
  async function resumeOnLaunch() {
    // "New tab" asks for an empty tab: the point is to open a different record.
    const params = new URLSearchParams(location.search)
    if (params.has('new')) {
      history.replaceState(null, '', location.pathname)
      return
    }

    try {
      const res = await fetch('/api/launch-target')
      const { path } = await res.json()
      if (path && await openPath(path)) return
    } catch { /* fall through to the last session */ }

    // A reload brings back this tab's own record. Without it every tab came
    // back on whichever file was opened last in *any* tab.
    const own = tabSession()
    if (own) {
      try { if (await openSession(own)) return } catch { /* fall through */ }
      // Gone (deleted, or the session store was cleared): not worth an error.
      parseError = null
      rememberTabSession(null)
    }

    try {
      const res = await fetch('/api/session/recent')
      const { recent } = await res.json()
      const last = (recent ?? []).find(r => r.available)
      if (last) await openSession(last.session_id)
    } catch { /* leave the empty state */ }
  }

  resumeOnLaunch()

  // Which record this browser tab has open. sessionStorage is per tab and
  // survives a reload, which is exactly the scope wanted; the backend is shared
  // by every tab, so it cannot keep this itself.
  const TAB_KEY = 'dspkit.tabSession'
  function tabSession() {
    try { return sessionStorage.getItem(TAB_KEY) } catch { return null }
  }
  function rememberTabSession(id) {
    try {
      if (id) sessionStorage.setItem(TAB_KEY, id)
      else sessionStorage.removeItem(TAB_KEY)
    } catch { /* private mode: reloads fall back to the most recent file */ }
  }

  /** A second tab on the same server, starting empty, for another record. */
  function openNewTab() {
    window.open(`${location.pathname}?new`, '_blank')
  }

  /** Go back to the file picker without dropping the session on the backend. */
  function closeSession() {
    clearTimeout(viewTimer)
    beginRun()
    lastRun = null
    loading = false
    viewFetching = false
    fileView = false
    splitView = false
    saveState.flush()
    rememberTabSession(null)
    file = null
    session = null
    sourcePath = null
    restored = false
    plotData = null
    plotError = null
    parseError = null
    resetParams()
  }

  /** Re-read the cached file with a layout the user changed by hand. */
  async function reparse() {
    if (!session) return
    parsing = true
    parseError = null
    const fd = new FormData()
    fd.append('session_id', session.session_id)
    fd.append('orientation', orientation)
    fd.append('header_row', String(headerRow))
    fd.append('time_col', String(timeCol))
    fd.append('fs', String(fsManual))
    try {
      const res  = await fetch('/api/session/reparse', { method: 'POST', body: fd })
      const data = await res.json()
      if (!res.ok) { parseError = data.detail; return }
      // Keep the original detection so the banner still explains what it found.
      session = { ...data, detected: session.detected, filename: session.filename }
      resetChain({ ...configured })
      applySessionDefaults(data.column_names, timeCol)
      plotData = null
    } catch (e) {
      parseError = e.message
    } finally {
      parsing = false
    }
  }

  function onFileChosen(f) {
    file = f
    plotData = null
    plotError = null
    previewExpanded = false
    layoutOpen = false
    createSession(f)
  }

  // Results can arrive after the user has moved on. Only the newest run wins.
  let runSeq = 0
  // The newest run's requests share one controller, so starting another run
  // cancels them rather than leaving them to finish unseen.
  let runAbort = null

  /** Start a run: supersede (and abort) the previous one. */
  function beginRun() {
    runAbort?.abort()
    runAbort = new AbortController()
    return { seq: ++runSeq, signal: runAbort.signal }
  }

  /**
   * Force-stop whatever is computing. Aborting the requests frees the page but
   * not the server, whose worker threads keep going until numpy returns; so
   * the server is restarted (backend engine_stop, run.py restarts it). The
   * session reloads from disk on the next request. Affects every open tab.
   */
  let stopping = $state(false)
  async function stopComputation() {
    if (stopping) return
    stopping = true
    beginRun()                 // abort this tab's requests; late results are ignored
    loading = false
    plotData = null
    plotError = 'Stopping…'
    try {
      const res = await fetch(`/api/engine/stop`, { method: 'POST' })
      if (!res.ok) {
        const d = await res.json().catch(() => ({}))
        plotError = `Stopped waiting, but the computation may still be running on the server: ${d.detail ?? res.status}`
        return
      }
      // Wait for the old process to go and the new one to answer.
      await new Promise(r => setTimeout(r, 800))
      for (let i = 0; i < 60; i++) {
        try {
          const h = await fetch(`/api/health`, { cache: 'no-store' })
          if (h.ok) {
            plotError = 'Stopped. Change a setting or press Run to compute again.'
            return
          }
        } catch { /* still restarting */ }
        await new Promise(r => setTimeout(r, 500))
      }
      plotError = 'Stopped, but the engine did not come back. Check the terminal DSPkit runs in.'
    } catch (e) {
      plotError = `Could not reach the server to stop it: ${e}`
    } finally {
      stopping = false
    }
  }

  // The last request issued, so changing preprocessing can replay it verbatim.
  let lastRun = null

  // KEEP_VIEW: a run does not clear plotData first. The previous result of the
  // same tab stays under the "Computing…" overlay until the new one replaces
  // it, so the charts stay mounted and keep the user's zoom (x and y) through
  // a new filter, channel or setting. switchTab, a new file and an error still
  // clear it; the charts' uirevision (PlotPanel) decides what else resets.

  /**
   * The one way activeTab changes. Switching analysis must not leave the
   * previous chart on screen — payload shapes differ between analyses, so a
   * stale one renders as a wrong or blank plot — and it must invalidate any
   * request still in flight. Done here rather than in an $effect so it can't
   * race the incoming control's auto-run.
   */
  function switchTab(tabId) {
    if (activeTab === tabId) return
    beginRun()
    clearTimeout(viewTimer)
    lastRun = null
    loading = false
    viewFetching = false
    plotData  = null
    plotError = null
    activeTab = tabId
  }

  /** One POST. Returns {data} or {error} rather than throwing. */
  /**
   * @param queryOverride  replaces the matching preprocessing query params for
   *   this one call. Only the Explorer uses it, to narrow the sample window for
   *   an O(N²) transform without touching the preprocessing panel the user set.
   * @param signal  the run's AbortSignal (from beginRun). An aborted request
   *   returns {aborted: true}: its run has been superseded, so no error shows.
   */
  async function post(endpoint, extraFields = {}, queryOverride = null, sessionOverride = null,
                      signal = null) {
    try {
      let url = buildPreprocUrl(endpoint)
      if (queryOverride) {
        const [path, qs] = url.split('?')
        const p = new URLSearchParams(qs ?? '')
        for (const [k, v] of Object.entries(queryOverride)) p.set(k, v)
        url = `${path}?${p.toString()}`
      }
      const res  = await fetch(url, {
        method: 'POST', body: buildFormData(extraFields, sessionOverride), signal,
      })
      const data = await res.json()
      if (res.ok) return { data }

      // A 404 here means the route does not exist, not that anything is wrong
      // with the request. That happens when the page has been updated but the
      // Python process behind it is still the one started before the update —
      // it loads its code once, at startup. "Not Found" gives no hint of that.
      if (res.status === 404 && /not found/i.test(String(data.detail ?? ''))) {
        return { error:
          'This analysis needs a newer version of the backend than the one running. ' +
          'Close the DSPkit window and start it again — the browser picks up changes ' +
          'on reload, but the Python process only at startup.' }
      }
      return { error: data.detail }
    } catch (e) {
      if (e?.name === 'AbortError') return { aborted: true }
      // fetch itself failed: the server is not answering at all.
      return { error:
        `Could not reach DSPkit (${e.message}). If the DSPkit window has been ` +
        'closed, start it again.' }
    }
  }

  // Linked plots have their own cancellation scope. Never cancel the waveform
  // request when another spectral selection supersedes the last one.
  async function linkedSpectra(range, nperseg, signal) {
    const crop = range ? { analysis_start: range[0], analysis_end: range[1] } : {}
    const [fft, psd] = await Promise.all([
      post('/api/spectral/fft', { window:'hann', scaling:'amplitude' }, crop, null, signal),
      post('/api/spectral/psd', { window:'hann', scaling:'density', nperseg }, crop, null, signal),
    ])
    if (signal.aborted) return
    if (!fft.data || !psd.data) throw Error(fft.error || psd.error || 'Spectrum unavailable.')
    return { fft:fft.data, psd:psd.data }
  }

  async function runAnalysis(endpoint, extraFields = {}) {
    if (!session) return
    if (signalCols.length === 0) { plotError = 'Select at least one channel.'; return }
    if (extraFields.signal_col === ALL_CHANNELS) return runFanout(endpoint, extraFields)

    lastRun = { kind: 'single', endpoint, extra: extraFields }
    const { seq, signal } = beginRun()
    loading = true
    // plotData stays on screen until the new result replaces it (see KEEP_VIEW).
    plotError = null
    const { data, error } = await post(endpoint, extraFields, null, null, signal)
    if (seq !== runSeq) return
    if (error) { plotError = error; plotData = null }
    else plotData = data
    loading = false
  }

  /**
   * Run a single-channel analysis once per selected channel, in parallel, and
   * collect the results into a small-multiples grid. Every endpoint that takes
   * one channel names the field `signal_col`, so this needs no per-analysis
   * knowledge. The session means each call re-uses the already-parsed file.
   */
  async function runFanout(endpoint, extraFields) {
    lastRun = { kind: 'fanout', endpoint, extra: extraFields }
    const { seq, signal } = beginRun()
    loading = true
    plotError = null
    const channels = [...signalCols]
    const results = await Promise.all(channels.map(async (ci) => {
      const { data, error } = await post(endpoint, { ...extraFields, signal_col: ci },
                                         null, null, signal)
      return { name: channelName(ci), col: ci, data, error }
    }))
    if (seq !== runSeq) return
    // A grid where every cell failed is just an error; show it as one.
    if (results.every(r => r.error)) { plotError = results[0].error; plotData = null }
    else plotData = { grid: results }
    loading = false
  }

  /**
   * One reference channel against every other selected channel, overlaid on a
   * single axis. Same fan-out as runFanout, but the results belong on one plot
   * rather than in a grid — comparing correlations is the whole point, and
   * separate panels make curves impossible to compare by eye.
   */
  async function runPairOverlay(endpoint, extraFields, refCol) {
    if (!session) return
    lastRun = { kind: 'overlay', endpoint, extra: extraFields, ref: refCol }
    const { seq, signal } = beginRun()
    loading = true
    plotError = null
    // The reference against itself comes first: for cross-correlation that is
    // the autocorrelation, which is the baseline the other curves are read
    // against — how much of the correlation is the channel's own structure.
    const targets = [refCol, ...signalCols.filter(c => c !== refCol)]

    const items = await Promise.all(targets.map(async (ci) => {
      const { data, error } = await post(endpoint, {
        ...extraFields, signal_col_x: refCol, signal_col_y: ci,
      }, null, null, signal)
      const label = ci === refCol
        ? `${channelName(ci)} (self)`
        : `${channelName(refCol)} → ${channelName(ci)}`
      return { name: label, col: ci, data, error }
    }))
    if (seq !== runSeq) return
    if (items.every(r => r.error)) { plotError = items[0].error; plotData = null }
    else plotData = { overlay: { ref: channelName(refCol), items } }
    loading = false
  }

  /**
   * The same analysis again with the display thinning switched off.
   *
   * Only the CSV export uses this. It is deliberately not cached: an export is
   * rare and can afford a round trip, where holding the full arrays in memory
   * against the chance of one would give back everything the thinning bought.
   */
  async function fetchFullData() {
    if (!lastRun || lastRun.kind !== 'single') return null
    const { data, error } = await post(lastRun.endpoint, {
      ...lastRun.extra, max_points: 0, include_raw: true,
      view_start: null, view_end: null,
    })
    return error ? null : data
  }

  /**
   * Ask the library whether a segment length is a good one, on this record.
   *
   * Not an analysis: it answers a question about the *parameters* rather than
   * producing a chart, so it returns to the caller instead of touching
   * plotData. That keeps a check from wiping the plot the user is comparing
   * against.
   */
  async function checkSegments(extra = {}) {
    if (!session || signalCols.length === 0) return null
    const { data, error } = await post('/api/spectral/segment_advice', extra)
    return error ? { verdict: 'error', advice: error } : data
  }

  /** The fan-out again with the thinning off, for a grid CSV export. */
  async function fetchFullGrid() {
    if (!lastRun || lastRun.kind !== 'fanout') return null
    const channels = [...signalCols]
    return Promise.all(channels.map(async (ci) => {
      const { data, error } = await post(lastRun.endpoint, {
        ...lastRun.extra, signal_col: ci, max_points: 0,
      })
      return { name: channelName(ci), col: ci, data, error }
    }))
  }

  /**
   * Re-fetch the visible window when the chart is zoomed.
   *
   * The series arrives thinned to a point budget, so magnifying it client-side
   * would just show bigger steps. Asking the server for the window spends the
   * same budget on a shorter span, which is what makes a zoom reveal detail —
   * the property `downsample.test.mjs` has always asserted, now paid for over
   * the wire instead of by sending the whole record up front.
   *
   * Deliberately quiet: `plotData` is left in place while the request is in
   * flight, so the chart does not blank on every drag. Debounced, because a
   * drag emits a relayout per frame.
   */
  let viewTimer = null
  let viewFetching = $state(false)   // a zoom re-fetch in flight, shown as a chip
  // A full run supersedes any zoom request, which then never clears the flag.
  $effect(() => { if (loading) viewFetching = false })
  // Endpoints that accept view_start / view_end (seconds for the time series,
  // Hz for the FFT, whose full-length spectrum is thinned the same way).
  const VIEW_ENDPOINTS = new Set([
    '/api/signal/timeseries', '/api/spectral/fft', '/api/spectral/autocorrelation',
    '/api/filter/apply', '/api/instantaneous', '/api/spectral/cross_correlation',
  ])
  function onViewChange(range, cellName = null, perCell = null) {
    if (lastRun?.kind === 'overview') return overviewViewChange(range)
    if (!lastRun || !VIEW_ENDPOINTS.has(lastRun.endpoint)) return
    if (lastRun.kind === 'fanout') return gridViewChange(range, cellName, perCell)
    if (lastRun.kind !== 'single') return
    // The window belongs to the run on screen now. Debounced, the request used
    // to read lastRun when it fired: after a tab switch that was the *new*
    // analysis, which got another tab's window (a frequency zoom sent to the
    // autocorrelation as lags), and its beginRun() aborted that tab's own run.
    const run = lastRun
    clearTimeout(viewTimer)
    viewTimer = setTimeout(async () => {
      if (lastRun !== run) return
      const { seq, signal } = beginRun()
      viewFetching = true
      const { data, error } = await post(run.endpoint, {
        ...run.extra,
        view_start: range?.[0] ?? null,
        view_end: range?.[1] ?? null,
      }, null, null, signal)
      if (seq !== runSeq) return
      viewFetching = false
      if (!error && data) plotData = data
    }, 250)
  }

  /**
   * The same for a small-multiples grid: every cell when the zoom is linked,
   * otherwise only the cell that was zoomed.
   */
  function gridViewChange(range, cellName, perCell = null) {
    const run = lastRun          // see onViewChange
    clearTimeout(viewTimer)
    viewTimer = setTimeout(async () => {
      if (lastRun !== run) return
      const { seq, signal } = beginRun()
      const cells = plotData?.grid
      if (!cells) return
      viewFetching = true
      const next = await Promise.all(cells.map(async (c) => {
        // perCell: name -> window, for unlinked cells re-fetched after a re-run
        let r = range
        if (perCell) {
          if (!(c.name in perCell)) return c
          r = perCell[c.name]
        } else if (cellName && c.name !== cellName) return c
        const { data, error } = await post(run.endpoint, {
          ...run.extra, signal_col: c.col,
          view_start: r?.[0] ?? null, view_end: r?.[1] ?? null,
        }, null, null, signal)
        return error || !data ? c : { ...c, data }
      }))
      if (seq !== runSeq) return
      viewFetching = false
      if (plotData?.grid) plotData = { grid: next, refetched: true }
    }, 250)
  }

  /**
   * The same for the Overview's time series: only that panel is re-fetched,
   * the PSD and FDD beside it stay as they are. The response echoes the window
   * as `view`, which is what the chart pins its axis to.
   */
  function overviewViewChange(range) {
    const run = lastRun          // see onViewChange
    clearTimeout(viewTimer)
    viewTimer = setTimeout(async () => {
      if (lastRun !== run) return
      const { seq, signal } = beginRun()
      viewFetching = true
      const res = await post('/api/signal/timeseries', {
        view_start: range?.[0] ?? null,
        view_end: range?.[1] ?? null,
      }, null, null, signal)
      if (seq !== runSeq) return
      viewFetching = false
      if (!plotData?.overview) return
      if (!res.error && res.data) plotData = { overview: { ...plotData.overview, ts: res } }
    }, 250)
  }

  /**
   * The Time-Frequency Explorer: one surface plus everything that reads it.
   *
   * Composed from the endpoints that already exist — the transform, the time
   * series and the PSD for the same channel under the same preprocessing — so
   * the three panels are guaranteed to be showing the same data. That is the
   * property the whole tab depends on; fetching them independently at different
   * times would quietly break it.
   */
  async function runExplorer(transform, params = {}) {
    if (!session || signalCols.length === 0) return
    lastRun = { kind: 'explorer', transform, extra: params }
    const { seq, signal } = beginRun()
    loading = true
    plotError = null

    const col = focusChannel === ALL_CHANNELS ? signalCols[0] : focusChannel
    const spec = transformById(transform)

    // An O(N^2) transform gets a capped window. It is intersected with whatever
    // preprocessing window is already set rather than replacing it — the user's
    // window is a statement about which part of the record is interesting, and
    // the cap is only about how much of it we can afford.
    const userWin = preprocWindowSamples()
    const plan = costPlan(transform, userWin.count, effectiveFs)
    const capFields = plan.capped
      ? { win_start: userWin.start + plan.start,
          win_end:   userWin.start + plan.start + plan.count,
          win_unit:  'samples' }
      : null

    const [tf, ts, psd] = await Promise.all([
      post(spec.endpoint, { signal_col: col, ...surfaceLimits(), ...params }, capFields,
           null, signal),
      post('/api/signal/timeseries', { signal_cols: JSON.stringify([col]) }, capFields,
           null, signal),
      post('/api/spectral/psd',
           { signal_cols: JSON.stringify([col]), window: 'hann', nperseg: 1024 }, capFields,
           null, signal),
    ])
    if (seq !== runSeq) return

    if (tf.error) { plotError = tf.error; plotData = null; loading = false; return }

    const z = surfaceOf(transform, tf.data)
    if (!z) {
      plotError = `${spec.label} returned no surface.`
      plotData = null
      loading = false
      return
    }

    // The side panels are a convenience, not a requirement: a surface with a
    // failed PSD is still worth looking at, so their errors do not sink the tab.
    const tsSig = ts.data?.signals?.[0]
    plotData = {
      explorer: {
        transform,
        tf: { times: tf.data.times, freqs: tf.data.freqs, z },
        ts: tsSig
          ? { times: ts.data.times_proc ?? ts.data.times_raw,
              values: tsSig.signal_proc ?? tsSig.signal_raw,
              name: tsSig.name }
          : null,
        psd: psd.data?.signals?.[0]
          ? { freqs: psd.data.freqs, values: psd.data.signals[0].Pxx }
          : null,
        notice: plan.notice,
        channel: channelName(col),
      },
    }
    loading = false
  }

  /**
   * The preprocessing window as absolute sample indices, so the Explorer's cap
   * can be expressed in the same terms and composed with it.
   */
  function preprocWindowSamples() {
    const n = session?.n_samples ?? 0
    if (!preproc.windowEnabled) return { start: 0, count: n }
    const fs = effectiveFs || 1
    const toSamples = (v) => preproc.winUnit === 'time' ? Math.round(v * fs) : Math.round(v)
    const rawStart = (preproc.winStart !== null && preproc.winStart !== '')
      ? toSamples(Number(preproc.winStart)) : 0
    const rawEnd = (preproc.winEnd !== null && preproc.winEnd !== '')
      ? toSamples(Number(preproc.winEnd)) : n
    const start = Math.max(0, Math.min(rawStart, n))
    const end   = Math.max(start, Math.min(rawEnd, n))
    return { start, count: end - start }
  }

  /**
   * The first look at a file: what the signals do, where their energy sits, and
   * — with 2+ channels — the FDD singular values that suggest candidate modes.
   * Composed from the existing endpoints so it honours preprocessing for free.
   */
  async function runOverview() {
    if (!session || signalCols.length === 0) return
    // A re-run (new preprocessing) keeps the time-series window it was zoomed
    // to; the PSD and FDD panels keep theirs through the chart's uirevision.
    const view = plotData?.overview?.ts?.data?.view ?? null
    lastRun = { kind: 'overview' }
    const { seq, signal } = beginRun()
    loading = true
    plotError = null
    const [ts, psd, fdd] = await Promise.all([
      post('/api/signal/timeseries',
           view ? { view_start: view[0], view_end: view[1] } : {}, null, null, signal),
      post('/api/spectral/psd', { window: 'hann', nperseg: 1024, scaling: 'density' },
           null, null, signal),
      signalCols.length >= 2
        ? post('/api/fdd/analyze', {
            window: 'hann', nperseg: 1024, mac_threshold: 0.8, n_crossings: 10,
          }, null, null, signal)
        : Promise.resolve({ skipped: 'FDD needs at least 2 selected channels.' }),
    ])
    if (seq !== runSeq) return
    if (ts.error && psd.error) { plotError = ts.error; plotData = null }
    else plotData = { overview: { ts, psd, fdd } }
    loading = false
  }
</script>
<svelte:window onpagehide={() => saveState.flush()} />

<div class="topbar">
  <span class="brand">
    <DspkitLogo size={24} />
    <span>DSPkit <span class="brand-sub">GUI</span></span>
  </span>

  {#if session}
    <div class="status-chips">
      <span class="status-chip ok" title={session.filename ?? file?.name}>
        <span class="dot"></span>{session.filename ?? file?.name}
      </span>
      <span class="status-chip ok">
        <span class="dot"></span>{nSignals} ch · {session.n_samples.toLocaleString()} samples
      </span>
      {#if session.fs}
        <span class="status-chip ok">
          <span class="dot"></span>{session.fs.toFixed(2)} Hz · {session.duration}s
        </span>
      {:else}
        <span class="status-chip">
          <span class="dot"></span>fs {fsManual} Hz ({rateSource})
        </span>
      {/if}
      <!-- Say so when the settings on screen were restored rather than chosen
           now — otherwise a filter left on last week silently shapes today's
           results. -->
      {#if session.detected?.t0}
        <span class="status-chip" title="Start time of the record, as written in the file">
          <span class="dot"></span>start {session.detected.t0}
        </span>
      {/if}
      {#if restored}
        <span class="status-chip" title="Channels, preprocessing and analysis
settings were restored from the last time this file was open.">
          <span class="dot"></span>settings restored
        </span>
      {/if}
    </div>
  {/if}

  <span style="flex:1"></span>
  <button class="topbar-icon-btn" onclick={openNewTab}
          title="Open another DSPkit tab, to look at a second record side by side"
          aria-label="New DSPkit tab">
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="3.5" y="5" width="17" height="14" rx="2" stroke="currentColor" stroke-width="1.6" />
      <line x1="12" y1="9" x2="12" y2="15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
      <line x1="9" y1="12" x2="15" y2="12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
    </svg>
  </button>
  <button class="topbar-icon-btn" onclick={() => aboutOpen = true}
          title="About DSPkit GUI" aria-label="About DSPkit GUI">
    <!-- Drawn rather than the ⓘ glyph, which most system fonts render thin
         and off-centre at this size. -->
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9.25" stroke="currentColor" stroke-width="1.6" />
      <line x1="12" y1="11" x2="12" y2="16.5" stroke="currentColor"
            stroke-width="1.9" stroke-linecap="round" />
      <circle cx="12" cy="7.6" r="1.2" fill="currentColor" />
    </svg>
  </button>
  <button class="topbar-icon-btn" onclick={() => rightOpen = !rightOpen}
          title={rightOpen ? 'Close settings' : 'Open settings'}>
    {rightOpen ? '✕' : '⚙'}
  </button>
</div>

{#if aboutOpen}
  <AboutDialog onclose={() => aboutOpen = false} />
{/if}

<div class="layout" class:right-open={rightOpen}>
  <!-- ── sidebar (data setup only) ── -->
  <aside class="sidebar">
    {#if hasParsed}
      <div class="signal-tabs" role="tablist" aria-label="Recording">
        <button id="signal-tab" role="tab" aria-selected={!fileView} aria-controls="signal-pane"
          tabindex={fileView ? -1 : 0} onkeydown={switchPane} onclick={() => fileView = false}>Signal</button>
        <button id="file-tab" role="tab" aria-selected={fileView} aria-controls="file-pane"
          tabindex={fileView ? 0 : -1} onkeydown={switchPane} onclick={() => fileView = true}>
          File &amp; quality{#if reviewQuality}<span aria-label="Review needed">!</span>{/if}
        </button>
      </div>
      <div id="signal-pane" class="record-pane" role="tabpanel" aria-labelledby="signal-tab" hidden={fileView}>
        {#if reviewQuality}
          <button class="quality-link" onclick={() => { fileView = true; document.getElementById('file-tab').focus() }}>
            {!session.fs && rateSource === 'assumed' ? 'Assumed 1000 Hz' : 'Review data quality'} &rarr;
          </button>
        {/if}
        <div class="info-grid">
          <div class="info-item">
            <div class="label">Samples</div>
            <div class="value">{session.n_samples.toLocaleString()}</div>
          </div>
          <div class="info-item">
            <div class="label">Channels</div>
            <div class="value">{nSignals}</div>
          </div>
          {#if effectiveFs}
            <div class="info-item">
              <div class="label">Sample rate</div>
              <div class="value">{Number(effectiveFs.toPrecision(6))} Hz</div>
            </div>
          {/if}
          {#if session.duration}
            <div class="info-item">
              <div class="label">Duration</div>
              <div class="value">{session.duration.toFixed(2)} s</div>
            </div>
          {/if}
        </div>

        {#if unsaved}
          <div role="alert">Recording changes could not be saved.
            <button class="btn-ghost" onclick={() => saveState.flush(session.session_id, recordingState(configured))}>Retry</button>
          </div>
        {/if}
        <ChannelSelect bind:rows onapply={rerunActive}
          columnNames={session.column_names}
          {timeCol}
          bind:selected={signalCols}
          bind:units={channelUnits}
        />

        <!-- Layout overrides — only needed when detection guessed wrong -->
        <PreprocessPanel preproc={configured} fs={effectiveFs} onchange={commitChain} {unevenTimes}
          canUndo={!!edits.past.length} canRedo={!!edits.future.length}
          {bypass} {toggleBypass} {moveChain} />
      </div>
    {/if}
    <div id="file-pane" class="record-pane" role={hasParsed ? 'tabpanel' : undefined}
      aria-labelledby={hasParsed ? 'file-tab' : undefined} hidden={hasParsed && !fileView}>
      <FileUpload
        {hasFile}
        {sourcePath}
        sessionId={session?.session_id ?? null}
        filename={session?.filename ?? file?.name}
        onfile={onFileChosen}
        onopen={(entry) => entry.source_path
          ? openPath(entry.source_path)
          : openSession(entry.session_id)}
        onclose={closeSession}
      />


      {#if hasParsed}
        <div class="settings-export">
          <button type="button" class="btn-ghost" disabled={restoring}
            onclick={() => downloadSettings(settingsSnapshot(session, currentSettings(), effectiveFs, preprocSummary))}>
            Export settings (.json)
          </button>
          <input hidden type="file" accept=".json,application/json" bind:this={settingsInput} onchange={loadSettings} />
          <button type="button" class="btn-ghost" disabled={restoring}
            onclick={() => settingsInput.click()}>Import settings (.json)</button>
          <div role="status">{importNotice}</div>
          <div class="detect-note">Current controls and file details only. No samples or results.</div>
        </div>
        <DataQuality bind:review={reviewQuality} {session} {timeCol} {orientation} {headerRow} {signalCols}
          rate={effectiveFs} source={rateSource} steps={preprocSummary}
          target={preproc.resampleEnabled ? preproc.targetFs : null} />

        {#if detectSummary}
          <div class="detect-banner">
            <div class="detect-title">Detected automatically</div>
            <div>{detectSummary}</div>
          </div>
        {/if}

        <!--
          Why no time column was used. Without this a record with one dropped
          sample is analysed at a made-up rate and looks entirely normal.
        -->
        {#if !session.fs && rateSource === 'assumed'}
          <div class="reject-banner warn" role="alert">Assuming 1000 Hz. Check the sample rate in File layout before interpreting time or frequency.</div>
        {/if}
        {#if detectRejection}
          <div class="reject-banner" class:warn={detectRejection.severity === 'warn'}>
            <div class="reject-title">
              {detectRejection.severity === 'warn' ? '⚠' : 'ℹ'}
              {detectRejection.headline}
            </div>
            <div class="reject-detail">{detectRejection.detail}</div>
            <div class="reject-detail">
              Analysing at <strong>{fsManual} Hz</strong>{
                rateSource === 'estimated' ? ' (this file’s median interval)' : ''
              }. Change it under File layout.
            </div>
          </div>
        {/if}

        <hr />
        <div style="padding:0 12px">
          <button class="sidebar-btn"
                  style="padding:6px 0;width:100%;text-align:left;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--text-muted);display:flex;justify-content:space-between"
                  onclick={() => layoutOpen = !layoutOpen}>
            File layout
            <span>{layoutOpen ? '▲' : '▼'}</span>
          </button>
        </div>
        {#if layoutOpen && isMat}
          <!-- A .mat file names its own axes, rate and channels, so there is no
               layout to override — only the variables it was read from to show. -->
          <div class="parse-opts">
            <div class="detect-note">Read from a MATLAB file. Variables used:</div>
            {#each Object.entries(session.detected.mat_sources ?? {}) as [role, v]}
              <div class="field">
                <span class="mat-role">{MAT_ROLES[role] ?? role}</span>
                <code class="mat-var">{Array.isArray(v) ? v.join(', ') : v}</code>
              </div>
            {/each}
            {#if !session.detected.fs}
              <div class="field">
                <label for="fs-man">Sample rate (Hz) — not in the file</label>
                <input id="fs-man" type="number" bind:value={fsManual} oninput={() => rateSource = 'manual'} min="0.001" step="1" />
              </div>
            {/if}
          </div>
        {:else if layoutOpen}
          <div class="parse-opts">
            <div class="detect-note">Only change these if the preview looks wrong.</div>
            <div class="field">
              <label for="orient">Orientation</label>
              <select id="orient" bind:value={orientation} onchange={reparse}>
                <option value="columns">Columns = signals</option>
                <option value="rows">Rows = signals</option>
                <option value="rows_labeled">Rows = signals, first cell is the name</option>
              </select>
            </div>
            <div class="field">
              <label for="hdr">Header row (-1 = none)</label>
              <input id="hdr" type="number" bind:value={headerRow} min="-1" step="1"
                     onchange={reparse} style="width:70px" />
            </div>
            <div class="field">
              <label for="tcol">Time column (-1 = none)</label>
              <select id="tcol" bind:value={timeCol} onchange={reparse}>
                <option value={-1}>-- none --</option>
                {#each session.column_names as name, i}
                  <option value={i}>{name}</option>
                {/each}
              </select>
            </div>
            {#if timeCol < 0}
              <div class="field">
                <label for="fs-man">Sample rate (Hz)</label>
                <input id="fs-man" type="number" bind:value={fsManual} oninput={() => rateSource = 'manual'} min="0.001" step="1" />
              </div>
            {/if}
          </div>
        {/if}

      {/if}
    </div>
  </aside>

  <!-- ── main ── -->
  <div class="main">
    {#if hasParsed}
      <AnalysisNav categories={CATEGORIES} active={activeCategory} select={selectCategory} />

      <!-- Sub-tabs for selected category -->
      {#if currentCategory && currentCategory.tabs.length > 1}
        <div class="sub-tab-bar">
          {#each currentCategory.tabs as tab}
            <button
              class="sub-tab-btn"
              class:active={activeTab === tab.id}
              onclick={() => switchTab(tab.id)}
            >{tab.label}</button>
          {/each}
        </div>
      {/if}

      <!-- Controls -->
      {#key settingsRevision}
      <AnalysisPanel
        bind:splitView
        bind:separate
        lastBandSweep={plotData?.band_sweep ?? []}
        {activeTab}
        {dualSignal}
        {columnNames}
        selected={signalCols}
        bind:focusChannel
        bind:pairX
        bind:pairY
        {loading}
        {plotError}
        {runAnalysis}
        filterFs={preproc.resampleEnabled && preproc.targetFs ? preproc.targetFs : effectiveFs}
        {checkSegments}
        {runOverview}
        {runPairOverlay}
        {runExplorer}
      />

      {/key}

      <!-- Plot area -->
      <div class="plot-area">
        {#if activeTab === 'datatable' && session?.preview?.length}
          <div class="preview-main">
            <div class="preview-main-header">
              <div class="preview-main-title">
                Data preview — {session.n_samples.toLocaleString()} rows × {session.n_columns} columns
              </div>
              {#if session.preview.length > PREVIEW_DEFAULT}
                <button class="btn-ghost" onclick={() => previewExpanded = !previewExpanded}>
                  {previewExpanded ? 'Show less' : `Show all ${session.preview.length} rows`}
                </button>
              {/if}
            </div>
            <div class="preview-main-wrap">
              <table class="preview-table-main">
                <thead>
                  <tr>
                    {#each session.column_names as name, i}
                      <th class:preview-col-time={i === timeCol}>{name}</th>
                    {/each}
                  </tr>
                </thead>
                <tbody>
                  {#each (previewExpanded ? session.preview : session.preview.slice(0, PREVIEW_DEFAULT)) as row}
                    <tr>{#each row as v}<td>{typeof v === 'number' ? v.toPrecision(6) : v}</td>{/each}</tr>
                  {/each}
                </tbody>
              </table>
            </div>
            <div class="preview-main-hint">
              Showing the first {session.preview.length} of {session.n_samples.toLocaleString()} rows.
              Pick a category above to analyse this data.
            </div>
          </div>
        {:else}
          <PlotPanel {analyseRange} {styles} bind:annotations
            {splitView} {separate} {linkedSpectra} {bypass}
            snapshot={() => settingsSnapshot(session, currentSettings(), effectiveFs, preprocSummary)}
            {activeTab} {plotData} {loading} {plotError}
            {preprocSummary} {filterBand} {filterResponse} {setFilterFromRange} {clearFilter}
            units={plotUnits}
            {fddPicks} {fddVectors} {fddBusy} {fddError}
            bind:fddNVec
            onFddPick={fddPick} onFddUnpick={fddUnpick}
            onFddClear={fddClear} onFddRun={runFddVectors}
            {onViewChange} {viewFetching} {fetchFullData} {fetchFullGrid}
            onStop={stopComputation}
            {activeCategory}
            dataKey={session?.session_id ?? ''}
          />
        {/if}
      </div>
    {:else if parseError}
      <div class="error">Could not read this file: {parseError}</div>
    {:else if parsing}
      <div class="status">Reading file…</div>
    {:else}
      <div class="empty-state">
        Drop a CSV, TSV, or TXT file on the left to begin — or pick one from
        Recent files.<br />
        Layout and sample rate are detected for you, and your signals plot straight away.
      </div>
    {/if}
  </div>

  <!-- ── right sidebar ── -->
  <RightSidebar bind:open={rightOpen} />
</div>
