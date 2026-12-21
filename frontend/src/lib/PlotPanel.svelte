<script>
  import { reportFile } from './report.js'
  let reportRoot
  let mainPane, overviewPane
  let splitPercent = $state(50)
  let panelWidth = $state(0)
  function fitPlots() {
    mainPane?.fit()
    overviewPane?.fit()
    splitPercent = 50
    gridCellH = null
    reportRoot.scrollTop = 0
  }
  function focusKey(e) {
    if (!reportRoot || e.repeat || e.altKey || e.ctrlKey || e.metaKey || document.querySelector('dialog[open]')) return
    const focused = reportRoot.querySelector('.figure-frame.focused .expand')
    if (e.key === 'Escape' && focused) { focused.click(); focused.focus({preventScroll:true}); return }
    if (e.key.toLowerCase() !== 'f' || e.target.closest('input,textarea,select,[contenteditable]')) return
    const button = focused ?? reportRoot.querySelector('.figure-frame:hover .expand') ??
      reportRoot.querySelector('.figure-frame:focus-within .expand') ?? reportRoot.querySelector('.expand')
    if (button) { e.preventDefault(); button.click() }
  }
  function setSplit(value) { splitPercent = Math.max(30,Math.min(70,value)) }
  function adjustSplit(e) {
    if (!e.currentTarget.hasPointerCapture(e.pointerId)) return
    const rect = e.currentTarget.parentElement.getBoundingClientRect()
    setSplit((e.clientX-rect.left)*100/rect.width)
  }
  let reporting = $state(false)
  let reportError = $state('')
  async function saveReport() {
    reporting = true
    reportError = ''
    try {
      const settings = snapshot()
      settings.annotations = annotations
      settings.channels = Array.from(styles ?? [])
      if (linkActive && spectra) settings.linkedSpectra = {
        seconds:xRange ?? null, window:'hann', nperseg:spectra.nperseg, scaling:'density', fftScaling:'amplitude'
      }
      await reportFile(reportRoot, settings,
        measuring && canMeasure ? measureText(markers,activeTab) : '', note,
        normalizeSignals ? 'Normalized display.' : 'Normalization off.')
    } catch (e) {
      reportError = 'Report could not be saved. ' + e.message
    } finally { reporting = false }
  }
  import { inspectionPlot, separatePlot, measureText, spectralPoint, harmonicGuides } from './measure.js'
  import { yAxisKeys } from './plotNavigation.js'
  import { onMount, untrack } from 'svelte'
  import PlotCanvas from './PlotCanvas.svelte'
  import ResizablePane from './ResizablePane.svelte'
  import { plotTheme, themeState } from './theme.svelte.js'
  import { buildPlot, buildPhasePlot, buildPairOverlay, buildExplorer,
           isDownsampledFor, MAX_PLOT_POINTS, HEATMAP_SCALES, LOG_Y_TABS,
           buildBlackmanTukey, buildSvBars } from './plotSpec.js'
  import { nearestIndex, spectrumAt, envelopeAt, describeResolution } from './explorer.js'
  import { ZOOMABLE, HEATMAP, X_AXIS } from './analyses.js'
  import { describeCriteria, describeEmpty, dominanceLabel } from './fdd.js'
  import { withUnit, psdUnit, csdUnit, squared, product } from './units.js'

  let {
    analyseRange, styles, annotations = $bindable([]),
    activeTab, plotData, loading, plotError, snapshot, splitView = false, separate = false, linkedSpectra, bypass,
    preprocSummary = [], filterBand = null, filterResponse = null,
    setFilterFromRange = null, clearFilter = null,
    units = {},
    fddPicks = [], fddVectors = null, fddBusy = false, fddError = null,
    fddNVec = $bindable(2),
    onFddPick = null, onFddUnpick = null, onFddClear = null, onFddRun = null,
    onViewChange = null, viewFetching = false, fetchFullData = null, fetchFullGrid = null,
    onStop = null, activeCategory = null, dataKey = '',
  } = $props()

  // Three shapes arrive here:
  //   {grid: [...]}      a single-channel analysis fanned out per channel
  //   {overview: {...}}  the composed first-look
  //   anything else      one analysis, one chart
  let grid     = $derived(plotData?.grid ?? null)
  let overview = $derived(plotData?.overview ?? null)
  let explorer = $derived(plotData?.explorer ?? null)
  let overlay  = $derived(plotData?.overlay ?? null)
  let single   = $derived(
    plotData && !grid && !overview && !overlay && !explorer ? plotData : null)

  // ── explorer: the picked time and frequency ────────────────────────────────
  // Slices are taken from the surface already in memory, so picking costs a
  // redraw rather than a request — which is what makes it feel like reading the
  // chart instead of querying it.
  let pickTime = $state(null)
  let pickFreq = $state(null)
  $effect(() => { const _ = plotData; pickTime = null; pickFreq = null })

  let explorerPick = $derived.by(() => {
    if (!explorer?.tf) return {}
    const { times, freqs, z } = explorer.tf
    const ti = pickTime != null ? nearestIndex(times, pickTime) : -1
    const fi = pickFreq != null ? nearestIndex(freqs, pickFreq) : -1
    return {
      time:      ti >= 0 ? times[ti] : null,
      timeIndex: ti >= 0 ? ti : null,
      spectrum:  ti >= 0 ? spectrumAt(z, ti) : null,
      freq:      fi >= 0 ? freqs[fi] : null,
      freqIndex: fi >= 0 ? fi : null,
      envelope:  fi >= 0 ? envelopeAt(z, fi) : null,
    }
  })

  let explorerSpec = $derived(
    explorer ? buildExplorer({ ...explorer, pick: explorerPick }, baseOpts) : null)

  let explorerRes = $derived(
    explorer?.tf ? describeResolution(explorer.tf.times, explorer.tf.freqs) : '')

  // ── FDD shapes: the copyable table ─────────────────────────────────────────
  // Tab-separated, because that is what pastes into a spreadsheet as columns.
  // Real and imaginary parts go alongside magnitude and phase: a shape usually
  // leaves here to be used in something else, and which form that wants is not
  // ours to guess.
  let svCopied = $state(false)

  // Channels down, one column per singular vector, is how a mode shape is
  // normally written and how it pastes into anything that expects shapes as
  // column vectors. The long form is one row per (frequency, vector) and is
  // the better shape for a spreadsheet you intend to filter or pivot.
  // Which response-spectrum quantity to draw. Pseudo by default because that
  // is the convention, with true available since they diverge as damping rises.
  let rsQuantity = $state('PSa')

  // Normalised by default: for a linear system the signature's shape does not
  // depend on the trigger level, so comparing shapes is the question. Raw
  // amplitudes just restate the level you triggered at.
  let rdtNormalize = $state(true)

  let svLayout = $state('byVector')   // 'byVector' | 'long'

  // A mode shape is normally tabulated as a signed real number: each vector is
  // already rotated so its largest channel is real and positive, so phases sit
  // near 0 or 180 and the sign alone says in-phase or out-of-phase. That reads
  // at a glance and pastes as a number. 'polar' is there for the cases where
  // the phases are not near 0/180 and the sign would be hiding something.
  let svForm = $state('signed')      // 'signed' | 'polar'

  /**
   * How far a channel's phase sits from the nearest of 0 or 180 degrees.
   * Near zero, the signed real value tells the whole story. Far from it, the
   * mode is genuinely complex and a single number cannot represent it.
   */
  const phaseOffAxis = (deg) => {
    const a = Math.abs(((deg % 360) + 360) % 360)
    return Math.min(a, Math.abs(180 - a), Math.abs(360 - a))
  }
  const OFF_AXIS_WARN = 15           // degrees

  /** True when any channel of any picked vector is far from a real mode. */
  let svComplexWarn = $derived.by(() => {
    if (!fddVectors?.points?.length) return null
    let worst = 0
    for (const pt of fddVectors.points) {
      for (const v of pt.vectors) {
        for (let i = 0; i < v.phase_deg.length; i++) {
          // A channel with almost no amplitude has a meaningless phase, so it
          // should not raise the alarm on its own.
          const rel = v.magnitude[i] / Math.max(...v.magnitude)
          if (rel < 0.15) continue
          worst = Math.max(worst, phaseOffAxis(v.phase_deg[i]))
        }
      }
    }
    return worst > OFF_AXIS_WARN ? worst : null
  })

  /** The number shown in a cell, in whichever form is selected. */
  function svCell(col, ci) {
    if (svForm === 'polar') {
      return `${col.magnitude[ci].toFixed(4)} ∠${col.phase_deg[ci].toFixed(1)}°`
    }
    // Signed real: the rotation has already put the dominant channel on the
    // positive real axis, so this is the projection onto that axis.
    const v = col.real[ci]
    return (Math.abs(v) < 5e-5 ? 0 : v).toFixed(4)
  }

  const TAB = '\t'
  const NL  = '\n'

  /** Flattened (frequency, singular vector) pairs — one per output column. */
  let svColumns = $derived.by(() => {
    if (!fddVectors?.points?.length) return []
    const out = []
    for (const pt of fddVectors.points) {
      for (const v of pt.vectors) {
        out.push({
          key: `${pt.freq_used.toPrecision(6)}|${v.sv}`,
          freq: pt.freq_used,
          sv: v.sv,
          sigma: v.singular_value,
          magnitude: v.magnitude,
          phase_deg: v.phase_deg,
          real: v.real,
          imag: v.imag,
        })
      }
    }
    return out
  })

  // Column charts of the same vectors, one per picked frequency; the Signed /
  // Mag-phase switch drives them as it drives the table.
  let svBars = $derived(fddVectors ? buildSvBars(fddVectors, { T, form: svForm }) : [])

  let svTable = $derived.by(() => {
    if (!fddVectors?.points?.length) return null
    const L = fddVectors.labels

    // What you copy matches what you are looking at.
    if (svLayout === 'byVector') {
      const cols = svColumns
      const head = ['channel', ...cols.map(c => `${c.freq.toPrecision(6)}Hz_SV${c.sv}`)]
      const block = (field) => L.map((lab, ci) =>
        [lab, ...cols.map(c => c[field][ci])].join(TAB))
      // Signed is one block of plain numbers, which is the point of it. Polar
      // needs both parts, so it writes two.
      if (svForm === 'signed') {
        return [head.join(TAB), ...block('real')].join(NL)
      }
      return [
        '# magnitude',
        head.join(TAB),
        ...block('magnitude'),
        '',
        '# phase_deg',
        head.join(TAB),
        ...block('phase_deg'),
      ].join(NL)
    }

    const head = ['freq_Hz', 'sv', 'singular_value',
      ...L.map(l => `${l}_mag`), ...L.map(l => `${l}_phase_deg`),
      ...L.map(l => `${l}_real`), ...L.map(l => `${l}_imag`)]
    const rows = []
    for (const pt of fddVectors.points) {
      for (const v of pt.vectors) {
        rows.push([pt.freq_used, v.sv, v.singular_value,
          ...v.magnitude, ...v.phase_deg, ...v.real, ...v.imag].join('\t'))
      }
    }
    return [head.join('\t'), ...rows].join('\n')
  })

  async function copySvTable() {
    if (!svTable) return
    try {
      await navigator.clipboard.writeText(svTable)
    } catch {
      // Clipboard access can be refused (permissions, or a non-secure origin).
      // Selecting the text is a worse experience but beats a button that does
      // nothing and says nothing.
      const ta = document.createElement('textarea')
      ta.value = svTable
      document.body.appendChild(ta); ta.select()
      try { document.execCommand('copy') } catch { /* nothing else to try */ }
      ta.remove()
    }
    svCopied = true
    setTimeout(() => { svCopied = false }, 1800)
  }

  /** A click anywhere on the FDD plot picks that frequency for a shape. */
  function onFddPlotClick(e) {
    const pt = e?.points?.[0]
    if (pt && onFddPick) onFddPick(pt.x)
  }

  /** A click on the surface sets both slices; a click elsewhere is ignored. */
  function onExplorerClick(e) {
    const pt = e?.points?.[0]
    if (!pt || pt.data?.type !== 'heatmap') return
    pickTime = pt.x
    pickFreq = pt.y
  }
  const clearPick = () => { pickTime = null; pickFreq = null }

  // ── display options (local state) ───────────────────────────────────────────
  let showPhase        = $state(false)
  let normalizeSignals = $state(false)
  // Log Y belongs to the category, not the tab: ticked on FFT it holds on PSD
  // and Peaks, and it is remembered across tab switches and sessions. Only
  // strictly positive quantities ever get it (LOG_Y_TABS, gated in plotSpec),
  // so it cannot reach a waveform.
  const LOGY_KEY = 'dspkit.logY'
  // Log by default where the quantity spans decades: spectra, and the FDD
  // singular values (multiChannel; its other tabs are not in LOG_Y_TABS).
  const LOGY_DEFAULT = { spectral: true, overview: true, multiChannel: true }
  let logYByCat = $state((() => {
    try { return JSON.parse(localStorage.getItem(LOGY_KEY) ?? '{}') ?? {} } catch { return {} }
  })())
  let yLogScale = $derived(logYByCat[activeCategory] ?? LOGY_DEFAULT[activeCategory] ?? false)
  function setLogY(v) {
    logYByCat = { ...logYByCat, [activeCategory]: !!v }
    try { localStorage.setItem(LOGY_KEY, JSON.stringify(logYByCat)) } catch { /* ignore */ }
  }

  // Distributions: which marks to draw. Overlaying several channels' histograms
  // gets busy fast, so being able to drop to curves only is the point.
  let showHist = $state(true)
  let showKde  = $state(true)

  // Shared row height for the small-multiples grid; every cell binds to it.
  let gridCellH = $state(null)

  // Which half of the cross-correlation lag axis to show.
  let lagSide = $state('both')
  $effect(() => { const _ = activeTab; lagSide = 'both' })

  // ── time-frequency surface scaling ─────────────────────────────────────────
  // dB by default: a linear-magnitude spectrogram of real vibration data is one
  // bright ridge on a black field, because the dynamic range is several decades.
  // These are display preferences, so they persist rather than reset per tab.
  const TF_KEY = 'dspkit.tfDisplay'
  let tfDb         = $state(true)
  let tfRangeDb    = $state(60)
  let tfClipPct    = $state(99)
  let tfColorscale = $state('Viridis')
  // A surface is worse than a heatmap for reading a value -- peaks occlude what
  // is behind them and perspective distorts magnitude -- so it is an opt-in
  // view, never the default. It is genuinely better at showing the shape of a
  // ridge, which is why it is here at all.
  let tfSurface3d  = $state(false)
  let tfLoaded     = false

  onMount(() => {
    try {
      const v = JSON.parse(localStorage.getItem(TF_KEY) ?? 'null')
      if (v) {
        tfDb = v.db ?? tfDb
        tfRangeDb = v.rangeDb ?? tfRangeDb
        tfClipPct = v.clipPct ?? tfClipPct
        tfColorscale = HEATMAP_SCALES.includes(v.colorscale) ? v.colorscale : tfColorscale
        tfSurface3d = v.surface3d ?? tfSurface3d
      }
    } catch { /* defaults are fine */ }
    tfLoaded = true
  })

  $effect(() => {
    const v = { db: tfDb, rangeDb: tfRangeDb, clipPct: tfClipPct, colorscale: tfColorscale, surface3d: tfSurface3d }
    if (!tfLoaded) return          // don't overwrite storage before it is read
    try { localStorage.setItem(TF_KEY, JSON.stringify(v)) } catch { /* ignore */ }
  })

  let isHeatmap = $derived(HEATMAP.has(activeTab))

  // Explorer is excluded: its whole point is clicking the surface to slice it,
  // and picking a cell off a rotated 3-D mesh is not a usable gesture.
  let canSurface3d = $derived(isHeatmap && activeTab !== 'explorer')

  // The distribution view is the only stats mode with marks to toggle;
  // joint, covariance and Mahalanobis return other shapes entirely.
  let isDistribution = $derived(activeTab === 'statistics' && !!single?.signals?.[0]?.xi)

  // The joint view uses the same two toggles: the histogram is the heatmap,
  // the KDE is the iso-probability contour set.
  let isJoint = $derived(activeTab === 'statistics' && !!single?.H)

  // Normality returns numbers that need reading, not just a chart, so the
  // interpretation strings the library writes are shown under the plot.
  let normalitySignals = $derived(
    activeTab === 'statistics' && single?.signals?.[0]?.normality ? single.signals : null)

  // ── PSD-specific axis controls ───────────────────────────────────────────────
  let psdXMin = $state('')
  let psdXMax = $state('')
  let psdYMin = $state('')
  let psdYMax = $state('')

  // Reset phase panel when switching tabs
  $effect(() => { const _ = activeTab; showPhase = false })


  // Reset PSD axis controls when switching away from psd tab
  $effect(() => {
    if (activeTab !== 'psd') {
      psdXMin = ''; psdXMax = ''; psdYMin = ''; psdYMax = ''
    }
  })

  // ── large-data downsampling ────────────────────────────────────────────────
  let showAllPoints = $state(false)
  $effect(() => { const _ = plotData; showAllPoints = false })

  // "All points" has to ask the server: the payload is already thinned there,
  // so turning off the client-side thinning alone redrew the same few points.
  let fullData = $state(null)
  let fullLoading = $state(false)
  $effect(() => { const _ = plotData; fullData = null })
  $effect(() => {
    if (!showAllPoints || !single?.decimated || !fetchFullData || fullData) return
    const want = single
    fullLoading = true
    fetchFullData().then((d) => {
      if (single === want && showAllPoints) fullData = d
    }).finally(() => { fullLoading = false })
  })
  let shownSingle = $derived(showAllPoints && fullData ? fullData : single)

  let isDownsampled = $derived(
    !!single && isDownsampledFor(activeTab, single) && !showAllPoints
  )

  // ── zoom-follows-resolution ────────────────────────────────────────────────
  // A long record is decimated to fit the point budget. When the user zooms in,
  // re-spend that budget on the visible window instead, up to the raw sample
  // rate — the data is already here, so no request is needed.
  let zoomable = $derived(ZOOMABLE.has(activeTab) && (!!single || !!grid))

  // Small multiples share one x-range by default: the cells are the same record
  // on a common time axis, so zooming them independently breaks the comparison
  // the grid exists for. Off, each cell keeps its own window.
  let sharedZoom = $state(true)
  let cellRanges = $state({})          // cell name -> [lo, hi], when not shared
  // Kept through a re-run (new filter or setting), like the shared zoom;
  // a tab change, a new file or toggling Linked zoom clears it.
  $effect(() => { const _ = dataKey, __ = activeTab, ___ = sharedZoom; cellRanges = {} })
  // The x zoom, shared by the tabs of this category with the same kind of
  // x-axis (X_AXIS) and kept while you stay in the category; a different
  // category starts unzoomed. Tabs without a kind keep their own zoom, which
  // a tab change clears. A new payload no longer clears it: re-running with
  // other settings keeps the band you were looking at.
  let zoomStore = $state({})
  let zoomKey = $derived(X_AXIS[activeTab] ? `axis:${X_AXIS[activeTab]}` : `tab:${activeTab}`)
  $effect(() => { const _ = activeCategory, __ = dataKey; zoomStore = {} })
  $effect(() => {
    const _ = activeTab
    untrack(() => {
      const z = { ...zoomStore }
      for (const k of Object.keys(z)) if (k.startsWith('tab:')) delete z[k]
      zoomStore = z
    })
  })
  let xRange = $derived(zoomStore[zoomKey] ?? null)
  function setXRange(v) { zoomStore = { ...zoomStore, [zoomKey]: v } }
  // The zoomed window: the one just dragged, or the one the server echoes back
  // after re-fetching it (a new payload clears xRange).
  let viewRange = $derived(xRange ?? single?.view ?? null)
  let gridZoomed = $derived(!!grid?.some(c => c.data?.view))
  // Tabs whose endpoint re-fetches the visible window on zoom.
  const VIEW_TABS = new Set([...ZOOMABLE, 'fft', 'autocorrelation', 'cross_correlation'])

  // ── filter band picking (PSD and FFT) ──────────────────────────────────────
  // Set cutoffs from the spectrum you are looking at. The default drag zooms,
  // which is not a selection and gives no feedback, so picking is an explicit
  // mode that switches Plotly to a horizontal select rectangle. The numbers
  // stay editable — a typed cutoff is often what you actually want.
  let bandPick = $derived(
    (activeTab === 'psd' || activeTab === 'fft') && !!single && !!setFilterFromRange
  )
  let picking = $state(false)
  let bandLo  = $state('')
  let bandHi  = $state('')

  // Only a real tab change discards the picked band. Depending on plotData too
  // meant every re-run — including the one applying the cutoff — wiped the
  // numbers the user had just selected.
  $effect(() => {
    const _ = activeTab
    picking = false; bandLo = ''; bandHi = ''
  })

  function onSelected(e) {
    const r = e?.range?.x
    if (!r) return
    bandLo = Number(Math.max(r[0], 0).toPrecision(4))
    bandHi = Number(Math.max(r[1], 0).toPrecision(4))
    picking = false          // one pick, then back to normal zooming
  }

  let bandReady = $derived(
    bandLo !== '' && bandHi !== '' && Number(bandHi) > Number(bandLo)
  )
  const applyBand = (kind) => setFilterFromRange(kind, Number(bandLo), Number(bandHi))

  // A payload that arrives unzoomed (a fresh run, or a tab just opened) while
  // the category holds a zoom: ask for that window, so a thinned spectrum or
  // series comes back at full resolution. A re-fetched payload carries the
  // window it was cut to (`view`), so this asks once and does not loop.
  $effect(() => {
    const z = xRange, d = single
    if (!z || !d || !VIEW_TABS.has(activeTab) || d.view) return
    untrack(() => onViewChange?.(z))
  })

  // The same for a grid re-run: its cells arrive unzoomed, so ask for the
  // window of every zoomed cell. A payload that is itself such a re-fetch
  // (`refetched`) is not asked again, so a cell that fails cannot loop.
  $effect(() => {
    const g = grid, z = xRange, cr = cellRanges, shared = sharedZoom
    if (!g || plotData?.refetched || !VIEW_TABS.has(activeTab)) return
    untrack(() => {
      if (shared) {
        if (z && g.some(c => c.data && !c.data.view)) onViewChange?.(z)
        return
      }
      const want = {}
      for (const c of g) {
        const r = cr[c.name]
        if (r && c.data && !c.data.view) want[c.name] = r
      }
      if (Object.keys(want).length) onViewChange?.(null, null, want)
    })
  })

  /** A chart spec with the shared zoom pinned on its x-axis. */
  function withZoom(spec, range) {
    if (!spec?.layout || !range) return spec
    return { ...spec, layout: { ...spec.layout,
      xaxis: { ...spec.layout.xaxis, range: [...range], autorange: false } } }
  }
  // The PSD's typed X range wins over the shared zoom.
  let pinZoom = $derived(
    !!X_AXIS[activeTab] && !!xRange &&
    !(activeTab === 'psd' && (psdXMin !== '' || psdXMax !== '')))

  /** Zoom inside one grid cell: drives every cell, or just its own. */
  function onCellRelayout(name, e) {
    if (!e || !grid) return
    if (e['xaxis.autorange']) {
      if (sharedZoom) setXRange(null)
      else cellRanges = { ...cellRanges, [name]: null }
      onViewChange?.(null, sharedZoom ? null : name)
      return
    }
    const lo = e['xaxis.range[0]'] ?? e['xaxis.range']?.[0]
    const hi = e['xaxis.range[1]'] ?? e['xaxis.range']?.[1]
    if (lo == null || hi == null) return
    if (sharedZoom) {
      if (xRange && Math.abs(xRange[0] - lo) < 1e-12 && Math.abs(xRange[1] - hi) < 1e-12) return
      setXRange([lo, hi])
    } else {
      const cur = cellRanges[name]
      if (cur && Math.abs(cur[0] - lo) < 1e-12 && Math.abs(cur[1] - hi) < 1e-12) return
      cellRanges = { ...cellRanges, [name]: [lo, hi] }
    }
    // Each cell arrives thinned like a single chart, so it needs its window
    // re-fetched too: all of them when linked, just this one otherwise.
    onViewChange?.([lo, hi], sharedZoom ? null : name)
  }

  // A resize makes Plotly emit {autosize: true}. It used to count as "reset
  // zoom", so anything that changed the plot's size right after a zoom (the
  // zoom chip appearing in the toolbar, a dragged pane) undid the zoom. Only a
  // double-click (xaxis.autorange) resets now.
  function onRelayout(e) {
    // No data for this tab yet: the chart is between two analyses, and any
    // range it reports is the previous tab's. Storing it would hand that range
    // to this tab (a frequency zoom landing on a lag axis).
    if (!e || (!single && !grid && !overlay)) return
    if (e['xaxis.autorange']) { setXRange(null); onViewChange?.(null); return }
    const lo = e['xaxis.range[0]'] ?? e['xaxis.range']?.[0]
    const hi = e['xaxis.range[1]'] ?? e['xaxis.range']?.[1]
    if (lo == null || hi == null) return
    // Ignore the echo of our own pinned range, which would loop.
    if (xRange && Math.abs(xRange[0] - lo) < 1e-12 && Math.abs(xRange[1] - hi) < 1e-12) return
    setXRange([lo, hi])
    // The series on screen is thinned to a point budget, so zooming has to ask
    // the server for the window rather than magnifying what is already here.
    onViewChange?.(xRange)
  }

  /**
   * Zoom on the Overview's time series. Like the Time series tab, it has to ask
   * the server for the window: what is on screen is thinned to a point budget,
   * and magnifying it only shows the thinning.
   */
  function onOverviewTsRelayout(e) {
    if (!e) return
    if (e['xaxis.autorange']) {
      if (overview?.ts?.data?.view) onViewChange?.(null)
      return
    }
    const lo = e['xaxis.range[0]'] ?? e['xaxis.range']?.[0]
    const hi = e['xaxis.range[1]'] ?? e['xaxis.range']?.[1]
    if (lo == null || hi == null) return
    const cur = overview?.ts?.data?.view
    if (cur && Math.abs(cur[0] - lo) < 1e-12 && Math.abs(cur[1] - hi) < 1e-12) return
    onViewChange?.([lo, hi])
  }

  /** Points actually drawn for the first series, so the gain is visible. */
  let drawnPoints = $derived.by(() => {
    if (!mainSpec?.traces?.length) return 0
    return mainSpec.traces.reduce((m, t) => Math.max(m, t.x?.length ?? 0), 0)
  })
  /** True once the window is small enough to be drawn at full sample rate. */
  // The server's own flag decides: a thinned payload is well under the client
  // budget, so counting drawn points called a decimated window "full rate".
  let atFullRate = $derived(!!viewRange && !single?.decimated && drawnPoints < MAX_PLOT_POINTS)

  // ── derived ─────────────────────────────────────────────────────────────────
  let canShowPhase = $derived(
    single !== null && (activeTab === 'fft' || activeTab === 'coherence')
  )
  let hasPhaseData = $derived(
    canShowPhase && (
      (activeTab === 'fft'       && single?.signals?.[0]?.phase != null) ||
      (activeTab === 'coherence' && single?.phase_deg != null)
    )
  )

  // ── theme ───────────────────────────────────────────────────────────────────
  // Resolved from the active theme; every colour flows from here so a theme
  // switch repaints the plots without touching this file.
  let T = $derived.by(() => {
    const _ = themeState.id, __ = themeState.custom
    return plotTheme()
  })

  /** Options shared by every chart on screen. */
  let baseOpts = $derived({
    styles,
    T,
    colors: T.series,
    normalize: normalizeSignals,
    yLog: yLogScale,
    psd: { yLog: yLogScale, xMin: psdXMin, xMax: psdXMax, yMin: psdYMin, yMax: psdYMax },
    downsample: !showAllPoints,
    lagSide,
    tf: { db: tfDb, rangeDb: tfRangeDb, clipPct: tfClipPct, colorscale: tfColorscale, surface3d: tfSurface3d },
    units,
    rsQuantity,
    rdtNormalize,
    showHist,
    showKde,
  })

  // Plotly keeps the user's zoom and pan (x and y) across redraws while this
  // key is unchanged: a new filter, channel or setting redraws the same chart
  // and leaves the view where it was. A new file, tab or category, or a change
  // of what the y values mean (Log Y, Normalize, units), starts the chart
  // afresh. A double-click still resets the view.
  let uirev = $derived(JSON.stringify(
    [rangeRevision, dataKey, activeCategory, activeTab, yLogScale, normalizeSignals, units]))

  let selecting = $state(false)
  let rangeRevision = $state(0)
  let sourceSlice = $derived(single?.view_samples && xRange &&
    single.view?.every((v,i) => v === xRange[i]) ? single.view_samples : null)
  function applyRange() {
    if (!sourceSlice || bypass || loading || viewFetching) return
    const slice = sourceSlice
    selecting = false
    setXRange(null)
    rangeRevision++
    analyseRange(slice)
  }
  $effect(() => { const scope = [dataKey,activeTab]; selecting = false })

  let linked = $state(false)
  let linkActive = $derived(linked && activeTab === 'timeseries' && !!single)
  let spectra = $state.raw(null)
  let spectraError = $state('')
  let spectraPending = $state(false)
  let interval = $derived(linkActive && xRange ? xRange.map(x => Number(x.toPrecision(7))).join(' to ') + ' s' : 'Full waveform')

  $effect(() => {
    const record = dataKey
    linked = false
  })

  // A higher-resolution waveform fetch replaces single but keeps both
  // numbers. It should not trigger a second pair of spectral requests.
  let processedRate = $derived(single?.fs_proc)
  let processedCount = $derived(single?.n_proc)

  $effect(() => {
    spectraError = ''
    spectraPending = false
    if (!linkActive || plotError) {
      spectra = null
      return
    }
    spectraPending = true
    if (loading) return
    const range = xRange ? [...xRange].sort((a,b) => a-b) : null
    const count = range ? Math.min(processedCount, Math.ceil((range[1]-range[0])*processedRate)) : processedCount
    const nperseg = Math.min(1024, Math.max(4, Math.floor(count / 2)))
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const result = await linkedSpectra(range,nperseg,controller.signal)
        if (!controller.signal.aborted) spectra = { ...result, nperseg, interval }
      } catch (e) {
        if (!controller.signal.aborted) {
          spectra = null
          spectraError = e.message
        }
      } finally {
        if (!controller.signal.aborted) spectraPending = false
      }
    },180)
    return () => { clearTimeout(timer); controller.abort() }
  })

  let linkedPlots = $derived.by(() => {
    if (!spectra || !linkActive) return []
    const options = { ...baseOpts, normalize:false, yLog:false, psd:{yLog:true}, cell:true }
    return [
      buildPlot('fft',spectra.fft,{ ...options, title:'FFT amplitude' }),
      buildPlot('psd',spectra.psd,{ ...options, title:'Welch PSD' })
    ]
  })

  let measuring = $state(false)
  let markers = $state([])
  let note = $state('')
  let notebook
  let observation = $state('')
  function remember(points = []) {
    const text = points.length ? [measureText(points,activeTab), note.trim()].filter(Boolean).join(' - ') : observation.trim()
    if (!text) return
    const capture = snapshot()
    const context = [new Date().toLocaleString(), activeTab, String(capture.preprocessingSteps || 'raw'), normalizeSignals ? 'normalized' : ''].filter(Boolean).join(' / ')
    annotations = [{ text, context, points:$state.snapshot(points), preprocessing:capture.settings.preproc }, ...annotations]
    if (points.length) note = ''
    else observation = ''
  }
  let canSplit = $derived(activeTab === 'timeseries' && !!shownSingle?.times_raw &&
    shownSingle.signals.some(s => s.signal_raw != null))
  let canMeasure = $derived(!!single && ['timeseries','fft','psd'].includes(activeTab))
  // One panel per channel. It takes the place of the Compare split.
  let panels = $derived(separate && activeTab === 'timeseries' && shownSingle?.signals?.length > 1
    ? shownSingle.signals.map(s => s.name) : [])
  let comparing = $derived(canSplit && splitView && !panels.length)

  $effect(() => {
    const scope = [dataKey,activeTab,normalizeSignals,plotData]
    markers = []
    reportError = ''
    note = ''
  })

  let spectral = $derived(activeTab === 'fft' || activeTab === 'psd')
  let snap = $state(true)
  let harmonics = $state(true)

  function markPoint(event) {
    const p = event?.points?.[0]
    if (!Number.isFinite(p?.x) || !Number.isFinite(p?.y)) return
    const next = { x:p.x, y:p.y, name:p.data.name ?? 'Trace', curve:p.curveNumber }
    if (spectral) {
      if (p.curveNumber >= shownSingle.signals.length) return
      Object.assign(next, spectralPoint(p, snap, !shownSingle.decimated))
      next.quantity = normalizeSignals ? 'Normalized' : mainSpec.layout.yaxis.title?.text || mainSpec.layout.yaxis.title
    }
    if (markers.length === 2) note = ''
    markers = markers.length === 2 ? [next] : [...markers,next]
  }

  let mainSpec = $derived.by(() => {
    if (!single) return null
    const spec = buildPlot(activeTab, shownSingle, {
      ...baseOpts,
      xRange: zoomable ? xRange : null,
      band: filterBand,
      dragmode: picking ? 'select' : null,
      response: filterResponse,
    })
    const view = pinZoom ? withZoom(spec, xRange) : spec
    let result = canMeasure ? inspectionPlot(view, comparing, measuring ? markers : []) : view
    if (panels.length) result = separatePlot(result, panels)
    if (result && spectral && measuring) {
      result.layout.hovermode = 'closest'
      const f = shownSingle.freqs
      if (harmonics && markers.length && f?.length) {
        harmonicGuides(result.layout, markers[0].x, xRange ?? [f[0], f.at(-1)])
      }
    }
    if ((linkActive || (selecting && activeTab === 'timeseries')) && result) {
      // Horizontal drag zooms the clock only. Keep both amplitude scales intact.
      result.layout.dragmode = 'zoom'
      for (const key of yAxisKeys(result.layout))
        result.layout[key] = { ...result.layout[key], fixedrange:true }
    }
    return result
  })
  // The autocorrelation tab can carry a second, linked panel: the spectrum
  // estimated from that autocorrelation.
  let btSpec = $derived(
    single?.blackman_tukey ? buildBlackmanTukey(single.blackman_tukey, baseOpts) : null)

  let phaseSpec = $derived(
    showPhase && hasPhaseData ? buildPhasePlot(activeTab, single, baseOpts) : null
  )

  // Several comparisons against one reference, drawn on a single axis.
  let overlaySpec = $derived(
    overlay
      ? (pinZoom ? withZoom : (s) => s)(
          buildPairOverlay(activeTab, overlay.items, { ...baseOpts, ref: overlay.ref }), xRange)
      : null
  )
  let overlayFailures = $derived(overlay ? overlay.items.filter(i => i.error) : [])

  let gridSpecs = $derived(
    grid
      ? grid.map(r => ({
          name: r.name,
          error: r.error,
          spec: r.data ? (pinZoom && sharedZoom ? withZoom : (s) => s)(buildPlot(activeTab, r.data, {
            ...baseOpts, cell: true, title: r.name,
            xRange: zoomable ? (sharedZoom ? xRange : (cellRanges[r.name] ?? null)) : null,
          }), xRange) : null,
        }))
      : []
  )

  // The overview's automatic peak picking runs on default thresholds nobody
  // chose, and too often marks noise or misses a mode. Off unless asked for;
  // the FDD tab is where picking is done with intent.
  let ovShowPeaks = $state(false)

  let overviewSpecs = $derived.by(() => {
    if (!overview) return null
    const { ts, psd, fdd } = overview
    return {
      // Pinned to the window the data was fetched for, so a zoom that brought
      // back finer data stays zoomed; a fresh run has no window and autoranges.
      ts:  ts.data  ? buildPlot('timeseries', ts.data, {
             ...baseOpts, title: 'Time series', xRange: ts.data.view ?? null }) : null,
      psd: psd.data ? buildPlot('psd', psd.data, { ...baseOpts, title: 'Power spectral density' }) : null,
      fdd: fdd.data
        ? buildPlot('fdd', ovShowPeaks ? fdd.data : { ...fdd.data, peak_freqs: [] }, {
            ...baseOpts,
            title: `FDD — Singular Values (${fdd.data.labels.length} ch: ${fdd.data.labels.join(', ')})`,
          })
        : null,
      tsError: ts.error, psdError: psd.error,
      fddError: fdd.error, fddSkipped: fdd.skipped,
      fddData: fdd.data ?? null,
    }
  })

  // The criteria a mode table was produced under, and what to say when nothing
  // met them. Both are derived so an empty result reads as an answer.
  let fddCriteria = $derived(describeCriteria(overviewSpecs?.fddData?.criteria))
  let fddEmpty = $derived(describeEmpty(
    overviewSpecs?.fddData?.criteria, overviewSpecs?.fddData?.labels ?? []))

  // The same, for the standalone FDD tab — where the thresholds are actually
  // tuned, so an empty result there most needs to say what it was measured
  // against.
  let singleFddCriteria = $derived(
    activeTab === 'fdd' ? describeCriteria(single?.criteria) : null)
  let singleFddEmpty = $derived(
    activeTab === 'fdd' ? describeEmpty(single?.criteria, single?.labels ?? []) : null)

  // ── CSV export ───────────────────────────────────────────────────────────────
  //
  // The headers already say `time_s` and `frequency_Hz`, so the amplitude
  // columns being bare was the odd one out — and a table pasted into a report
  // is exactly where nobody can ask what the numbers were in. Channel units go
  // into the header for the same reason they go onto the axis.
  const uName = (name) => withUnit(name, units.byName?.[name] ?? '')

  /** Build [headers, rows] for one analysis payload, or null if unsupported. */
  function csvFor(tab, d) {
    let headers = [], rows = []

    if (tab === 'timeseries') {
      // The plotted trace travels under the processed names whether or not any
      // preprocessing is on; raw is only the optional ghost.
      const times = d.times_proc ?? d.times_raw
      headers = ['time_s', ...d.signals.map(s => uName(s.name))]
      const arr = d.signals.map(s => s.signal_proc ?? s.signal_raw)
      for (let i = 0; i < times.length; i++) rows.push([times[i], ...arr.map(a => a[i])])

    } else if (tab === 'fft') {
      headers = ['frequency_Hz', ...d.signals.flatMap(s => [uName(s.name), `${s.name}_phase_deg`])]
      for (let i = 0; i < d.freqs.length; i++)
        rows.push([d.freqs[i], ...d.signals.flatMap(s => [s.amplitude[i], s.phase?.[i] ?? ''])])

    } else if (tab === 'psd') {
      headers = ['frequency_Hz',
                 ...d.signals.map(s => withUnit(s.name, psdUnit(units.byName?.[s.name] ?? '')))]
      for (let i = 0; i < d.freqs.length; i++)
        rows.push([d.freqs[i], ...d.signals.map(s => s.Pxx[i])])

    } else if (tab === 'autocorrelation') {
      headers = ['lag_s', ...d.signals.map(s => d.normalized === false
        ? withUnit(s.name, squared(units.byName?.[s.name] ?? '')) : s.name)]
      for (let i = 0; i < d.lags.length; i++)
        rows.push([d.lags[i], ...d.signals.map(s => s.acf[i])])

    } else if (tab === 'cross_correlation') {
      headers = ['lag_s', withUnit('CCF',
        d.normalized === false ? product(units.x ?? '', units.y ?? '') : '')]
      for (let i = 0; i < d.lags.length; i++) rows.push([d.lags[i], d.ccf[i]])

    } else if (tab === 'csd') {
      headers = ['frequency_Hz', withUnit('magnitude', csdUnit(units.x ?? '', units.y ?? '')), 'phase_deg']
      for (let i = 0; i < d.freqs.length; i++) rows.push([d.freqs[i], d.magnitude[i], d.phase_deg[i]])

    } else if (tab === 'coherence') {
      headers = ['frequency_Hz', 'coherence', 'phase_deg']
      for (let i = 0; i < d.freqs.length; i++)
        rows.push([d.freqs[i], d.Cxy[i], d.phase_deg?.[i] ?? ''])

    } else if (tab === 'filter') {
      headers = ['time_s', withUnit('raw', units.focus ?? ''), withUnit('filtered', units.focus ?? '')]
      for (let i = 0; i < d.times.length; i++)
        rows.push([d.times[i], d.signal_raw[i], d.signal_filtered[i]])

    } else if (tab === 'peaks') {
      headers = ['frequency_Hz', withUnit('amplitude', units.focus ?? ''),
                 'prominence', 'bandwidth_Hz', 'Q_factor']
      for (let i = 0; i < d.peak_freqs.length; i++)
        rows.push([d.peak_freqs[i], d.peak_values[i], d.prominences[i], d.bandwidths[i], d.q_factors[i]])

    } else if (tab === 'indicators') {
      headers = ['window_centre_s', withUnit('rms', units.focus ?? ''), withUnit('mean', units.focus ?? ''),
                 withUnit('peak', units.focus ?? ''), 'crest_factor',
                 d.excess ? 'excess_kurtosis' : 'kurtosis', 'dominant_freq_Hz', 'spectral_entropy']
      for (let i = 0; i < d.times.length; i++)
        rows.push([d.times[i], d.w_rms[i], d.w_mean[i], d.w_peak[i], d.w_crest[i],
                   d.w_kurtosis[i], d.w_dominant_freq[i], d.w_entropy[i]])

    } else if (tab === 'fdd') {
      // sv1_sv2_dB travels with the export: a mode list pasted into a report is
      // exactly where the reader can no longer see what was required to make it.
      headers = ['mode', 'frequency_Hz', 'damping_pct', 'sv1_sv2_dB', ...d.labels]
      for (let i = 0; i < d.peak_freqs.length; i++)
        rows.push([i + 1, d.natural_freqs?.[i] ?? d.peak_freqs[i],
          d.damping_ratios?.[i] != null ? d.damping_ratios[i] * 100 : '',
          d.peak_dominance_db?.[i] ?? '',
          ...(d.modes[i] ?? [])])

    } else { return null }

    return [headers, rows]
  }

  function download(name, headers, rows) {
    const csv = [headers.join(','), ...rows.map(r => r.join(','))].join('\n')
    const a = Object.assign(document.createElement('a'), {
      href: URL.createObjectURL(new Blob([csv], { type: 'text/csv' })),
      download: name,
    })
    a.click()
    URL.revokeObjectURL(a.href)
  }

  import { completeGrid } from './exportCheck.js'
  let csvError = $state('')
  $effect(() => { plotData; csvError = '' })
  let exporting = $state(false)

  /**
   * Export what was computed, not what was drawn.
   *
   * The chart is fed a series thinned to a point budget — that is what makes a
   * long record usable. A CSV built from the same arrays would be a *picture*
   * of the data saved as numbers, which is a quiet way to corrupt someone's
   * analysis. So the export asks the server again with the thinning turned off
   * and writes that. It falls back to the drawn arrays only when there is no
   * way to re-fetch, and then only for a response that was never thinned.
   */
  async function exportCsv(tab = activeTab, d = single, name = `${activeTab}.csv`) {
    if (!d || exporting) return
    csvError = ''
    let full = d
    if (d.decimated && fetchFullData) {
      exporting = true
      try {
        full = await fetchFullData()
      } catch {
        full = null
      } finally {
        exporting = false
      }
    }
    if (!full || full.decimated) {
      csvError = 'CSV not saved. Full resolution unavailable. Retry the analysis and export again.'
      return
    }
    const built = csvFor(tab, full)
    if (!built) return
    download(name, built[0], built[1])
  }

  /**
   * Grid export: one file, with a channel column identifying each block.
   *
   * Same rule as the single export — what was computed, not what was drawn.
   * The cells come from a fan-out, so re-fetching means re-running the analysis
   * once per channel with the thinning off.
   */
  async function exportGridCsv() {
    const usable = gridSpecs.filter((_, i) => grid[i].data)
    if (!usable.length || exporting) return
    csvError = ''
    const original = grid
    const tab = activeTab
    let cells = original
    if (grid.some(c => c.data?.decimated) && fetchFullGrid) {
      exporting = true
      try {
        cells = await fetchFullGrid()
      } catch {
        cells = null
      } finally {
        exporting = false
      }
    }
    if (original !== grid || tab !== activeTab || !completeGrid(original, cells)) {
      csvError = 'CSV not saved. Full data required for every channel. Retry the analysis and export again.'
      return
    }
    let headers = null
    const rows = []
    for (const cell of cells) {
      const built = csvFor(tab, cell.data)
      if (!built) {
        csvError = 'CSV unavailable for ' + cell.name
        return
      }
      if (!headers) headers = ['channel', ...built[0]]
      for (const r of built[1]) rows.push([cell.name, ...r])
    }
    if (!headers) return
    download(`${activeTab}_all_channels.csv`, headers, rows)
  }

  /**
   * Overlay export: shared x column, one column per compared channel.
   *
   * This path does *not* re-fetch, so it must never see a thinned response.
   * It cannot today — the overlay only runs on the pair tabs, none of which
   * thin — but that is a property of which endpoints happen to take a point
   * budget, not a guarantee. The guard below is a tripwire: if one of them is
   * ever thinned, this refuses rather than quietly writing a picture of the
   * data as numbers.
   */
  let overlayExportError = $state(null)
  function exportOverlayCsv() {
    const usable = overlay.items.filter(i => i.data)
    if (!usable.length) return
    if (usable.some(i => i.data.decimated)) {
      overlayExportError =
        'This analysis now thins its result for display, and the overlay export ' +
        'cannot yet ask for the full one. Export the channels one at a time ' +
        'until it can.'
      return
    }
    overlayExportError = null
    const d0 = usable[0].data
    const xName = activeTab === 'cross_correlation' ? 'lag_s' : 'frequency_Hz'
    const xs = activeTab === 'cross_correlation' ? d0.lags : d0.freqs
    const pick = (d) =>
      activeTab === 'cross_correlation' ? d.ccf :
      activeTab === 'coherence'         ? d.Cxy : d.magnitude
    const headers = [xName, ...usable.map(i => i.name)]
    const cols = usable.map(i => pick(i.data))
    const rows = []
    for (let i = 0; i < xs.length; i++) rows.push([xs[i], ...cols.map(c => c[i] ?? '')])
    download(`${activeTab}_vs_all.csv`, headers, rows)
  }

  // Checking toolbar availability must never materialize every CSV row.
  const csvTabs = new Set(['timeseries','fft','psd','autocorrelation','cross_correlation',
    'csd','coherence','filter','peaks','indicators','fdd'])
  let csvSupported = $derived(!!single && csvTabs.has(activeTab))
  let gridCsvSupported = $derived(csvTabs.has(activeTab) && !!grid?.some(c => c.data))
</script>

<svelte:window onkeydown={focusKey} />
{#snippet divider()}
  <div class="divider" role="slider" aria-orientation="horizontal" aria-label="Resize plot columns"
    tabindex="0" aria-valuenow={Math.round(splitPercent)} aria-valuemin="30" aria-valuemax="70"
    title="Drag to resize columns. Double-click to reset."
    onpointerdown={e => e.currentTarget.setPointerCapture(e.pointerId)}
    onpointermove={adjustSplit} ondblclick={() => splitPercent = 50}
    onkeydown={e => {
      if (e.key === 'Home') splitPercent = 50
      else if (e.key === 'End') splitPercent = 70
      else if (e.key === 'ArrowLeft') setSplit(splitPercent-3)
      else if (e.key === 'ArrowRight') setSplit(splitPercent+3)
      else return
      e.preventDefault()
    }}></div>
{/snippet}
<div class="plot-wrap" bind:clientWidth={panelWidth} class:narrow={panelWidth < 640}
  style:--split={splitPercent + '%'} class:linked={linkActive} class:comparing={comparing} bind:this={reportRoot}>
  {#if reportError}<div role="alert" class="ov-fail">{reportError}</div>{/if}

  {#if csvError}<div role="alert" class="ov-fail">{csvError}</div>{/if}
  <!-- toolbar -->
  {#if plotData}
    <div class="plot-toolbar">
      {#if overview || single || overlay || grid}
        <button class="btn-ghost fit-plots" title="Fit panels to the available space without resetting zoom" onclick={fitPlots}>Fit</button>
      {/if}
      <!-- Provenance first: what is plotted has been through this. -->
      {#if bypass}
        <span class="prov-chip on">Bypassed</span>
      {:else if preprocSummary.length}
        <span class="prov-chip on" title="Applied before every analysis">
          ⚙ {preprocSummary.join(' · ')}
        </span>
      {:else}
        <span class="prov-chip">raw data</span>
      {/if}
      <span class="plot-toolbar-sep"></span>
      {#if activeTab === 'timeseries'}
        <button class="seg-btn" class:on={selecting} aria-pressed={selecting}
          title="Drag across the waveform, then apply the interval to all analyses. Undo restores the previous trim."
          onclick={() => selecting = !selecting}>Select range</button>
        {#if selecting && !xRange}<span>Drag across the waveform</span>{/if}
        {#if xRange}
          <button class="btn-ghost" disabled={bypass || loading || viewFetching || !sourceSlice || sourceSlice[1]-sourceSlice[0] < 2}
            title="Trim before preprocessing, using original samples. Undo in the sidebar."
            onclick={applyRange}>Analyse range</button>
          {#if bypass}<span>Turn off bypass to trim</span>
          {:else if sourceSlice}<span>{(sourceSlice[1]-sourceSlice[0]).toLocaleString()} source samples</span>
          {:else if single?.view && !viewFetching && single.view.every((v,i) => v === xRange[i])}
            <span>Choose an interval with increasing timestamps</span>
          {/if}
        {/if}
        <button class="seg-btn" class:on={linked} aria-pressed={linked}
          title="Drag across the waveform to analyse that interval. Reset zoom for the full record."
          onclick={() => linked = !linked}>Link FFT + PSD</button>
      {/if}
      <button class="btn-ghost" title="Saved observations and measurements for this recording"
        onclick={() => { observation = ''; notebook.showModal() }}>Notes ({annotations.length})</button>
      <dialog class="record-editor" bind:this={notebook}>
        <h3>Recording notes</h3>
        <textarea aria-label="Observation" maxlength="1200" placeholder="Add an observation" bind:value={observation}></textarea>
        <footer>
          <button class="btn-ghost" onclick={() => notebook.close()}>Close</button>
          <button class="btn" disabled={!observation.trim()} onclick={() => remember()}>Save observation</button>
        </footer>
        {#each annotations as entry, index}
          <article>
            <small>{entry.context}</small>
            <p>{entry.text}</p>
            {#if entry.preprocessing}
              <details><summary>Saved preprocessing</summary>{JSON.stringify(entry.preprocessing)}</details>
            {/if}
            <button class="btn-ghost" onclick={() => {
              if (confirm('Delete this saved note?')) annotations = annotations.filter((_,i) => i !== index)
            }}>Delete</button>
          </article>
        {/each}
      </dialog>
      <button class="btn-ghost" onclick={saveReport} disabled={loading || reporting || viewFetching || spectraPending}
        title="Save displayed 2D plots and current settings as a printable HTML report">
        {reporting ? 'Saving...' : 'Report'}
      </button>
      {#if activeTab === 'timeseries' && splitView && !panels.length && !canSplit && !loading && !plotError}
        <span role="status">To compare, apply a filter, detrend or resample. Trimming alone keeps values unchanged.</span>
      {/if}
      {#if canMeasure}
        <button class="btn-ghost" aria-pressed={measuring} onclick={() => { picking = false; measuring = !measuring }}>
          {spectral ? (measuring ? 'End cursor' : 'Spectral cursor') : (measuring ? 'End measurement' : 'Measure')}
        </button>
        {#if measuring}
          {#if spectral}
            <label title="Use the nearest strict local maximum within five bins. Otherwise keep the clicked value.">
              <input type="checkbox" disabled={!!shownSingle.decimated} bind:checked={snap} /> Snap to peak
            </label>
            <label title="Expected multiples of A, from 2x through 6x. These guides do not indicate detected peaks.">
              <input type="checkbox" bind:checked={harmonics} /> Harmonics of A
            </label>
            {#if shownSingle.decimated}<span>Zoom in for peak snapping</span>{/if}
          {/if}
          <span class="measurement" aria-live="polite">{markers.length ? measureText(markers,activeTab) : spectral ? 'Click A, then B for frequency difference' : 'Click two displayed points'}</span>
          {#if markers.length}
            <input aria-label="Measurement note" placeholder="Add a note" maxlength="160" bind:value={note} />
            <button class="btn-ghost" onclick={() => remember(markers)}>Save measurement</button>
            <button class="btn-ghost" onclick={() => { markers = []; note = '' }}>Clear</button>
          {/if}
        {/if}
      {/if}
      {#if canShowPhase}
        <label><input type="checkbox" bind:checked={showPhase} /> Phase</label>
      {/if}
      <label><input type="checkbox" bind:checked={normalizeSignals} /> Normalize</label>
      {#if LOG_Y_TABS.has(activeTab) && !overview}
        <label title="Applies to every tab of this category, and is remembered">
          <input type="checkbox" checked={yLogScale}
                 onchange={(e) => setLogY(e.currentTarget.checked)} /> Log Y</label>
      {/if}
      {#if activeTab === 'random_decrement' && single?.levels}
        <label title="Divide each signature by its own peak. For a linear system the shapes then coincide; separation means they do not.">
          <input type="checkbox" bind:checked={rdtNormalize} /> Normalise
        </label>
        <span class="plot-toolbar-sep"></span>
      {/if}
      {#if activeTab === 'response_spectrum' && single?.curves}
        <span class="plot-toolbar-grouplabel">show</span>
        <select bind:value={rsQuantity} class="plot-axis-input" style="width:auto"
                aria-label="Which quantity to plot">
          <option value="PSa">Pseudo-acceleration</option>
          <option value="PSv">Pseudo-velocity</option>
          <option value="Sd">Displacement</option>
          <option value="Sv">Velocity (true)</option>
          <option value="Sa">Acceleration (true)</option>
        </select>
        <span class="plot-toolbar-sep"></span>
      {/if}
      {#if isDistribution || isJoint}
        <label><input type="checkbox" bind:checked={showHist} /> Histogram</label>
        <label><input type="checkbox" bind:checked={showKde} /> KDE</label>
      {/if}
      {#if grid && ZOOMABLE.has(activeTab)}
        <span class="plot-toolbar-sep"></span>
        <label title="Zooming one cell zooms them all, so the panels stay comparable">
          <input type="checkbox" bind:checked={sharedZoom} /> Linked zoom
        </label>
        {#if gridZoomed || (sharedZoom ? xRange : Object.values(cellRanges).some(Boolean))}
          <button class="btn-ghost"
                  onclick={() => { setXRange(null); cellRanges = {}; onViewChange?.(null) }}>
            Reset zoom
          </button>
        {/if}
      {/if}
      {#if isDownsampled || showAllPoints}
        <label title="Draw every sample of the record. On a long record each redraw then takes a second or more; zooming in already shows every sample once the view is short enough."><input type="checkbox" bind:checked={showAllPoints} /> All points</label>
        {#if fullLoading}<span class="zoom-chip">fetching every sample…</span>{/if}
      {/if}
      {#if bandPick}
        <span class="plot-toolbar-sep"></span>
        <span class="plot-toolbar-group">
          <span class="plot-toolbar-grouplabel">Filter</span>
          <button class="seg-btn pick-btn" class:on={picking}
                  onclick={() => { measuring = false; picking = !picking }}
                  title="Then drag across the spectrum to select a frequency band">
            {picking ? '✓ drag across the plot…' : '⌖ Pick from plot'}
          </button>
          <input type="number" bind:value={bandLo} placeholder="from Hz"
                 class="plot-axis-input" min="0" step="any" aria-label="Band lower edge (Hz)" />
          <input type="number" bind:value={bandHi} placeholder="to Hz"
                 class="plot-axis-input" min="0" step="any" aria-label="Band upper edge (Hz)" />
          <span class="seg">
            <button class="seg-btn" disabled={!bandReady} onclick={() => applyBand('highpass')}
                    title="Keep everything above the lower edge">High-pass</button>
            <button class="seg-btn" disabled={!bandReady} onclick={() => applyBand('lowpass')}
                    title="Keep everything below the upper edge">Low-pass</button>
            <button class="seg-btn" disabled={!bandReady} onclick={() => applyBand('bandpass')}
                    title="Keep only this band">Band-pass</button>
          </span>
        </span>
        {#if filterBand?.hp || filterBand?.lp}
          <button class="btn-ghost" onclick={clearFilter}>Remove filter</button>
        {/if}
      {/if}
      {#if isHeatmap}
        <span class="plot-toolbar-sep"></span>
        <label><input type="checkbox" bind:checked={tfDb} /> dB</label>
        {#if tfDb}
          <span class="plot-toolbar-group">
            <span class="plot-toolbar-grouplabel">range</span>
            <input type="number" bind:value={tfRangeDb} min="10" max="160" step="10"
                   class="plot-axis-input" aria-label="Dynamic range below peak (dB)" />
            <span class="plot-toolbar-grouplabel">dB below peak</span>
          </span>
        {:else}
          <span class="plot-toolbar-group">
            <span class="plot-toolbar-grouplabel">clip at</span>
            <input type="number" bind:value={tfClipPct} min="50" max="100" step="1"
                   class="plot-axis-input" aria-label="Upper percentile clip" />
            <span class="plot-toolbar-grouplabel">th pct</span>
          </span>
        {/if}
        <span class="plot-toolbar-group">
          <span class="plot-toolbar-grouplabel">colour</span>
          <select bind:value={tfColorscale} class="plot-axis-input" style="width:auto"
                  aria-label="Colour ramp">
            {#each HEATMAP_SCALES as c}<option value={c}>{c}</option>{/each}
          </select>
        </span>
        {#if canSurface3d}
          <span class="plot-toolbar-sep"></span>
          <label title="Drag to rotate, shift-drag to pan, scroll to zoom, double-click to reset. Good for seeing the shape of a ridge; the flat view is better for reading a value off it, since peaks hide what is behind them.">
            <input type="checkbox" bind:checked={tfSurface3d} /> 3D surface
          </label>
        {/if}
      {/if}
      {#if activeTab === 'cross_correlation'}
        <span class="plot-toolbar-sep"></span>
        <span class="plot-toolbar-group">
          <span class="plot-toolbar-grouplabel">Lags</span>
          <span class="seg">
            <button class="seg-btn" class:on={lagSide === 'both'}
                    onclick={() => lagSide = 'both'}>Both</button>
            <button class="seg-btn" class:on={lagSide === 'positive'}
                    onclick={() => lagSide = 'positive'}>Positive</button>
            <button class="seg-btn" class:on={lagSide === 'negative'}
                    onclick={() => lagSide = 'negative'}>Negative</button>
          </span>
        </span>
      {/if}
      {#if zoomable && viewRange}
        <span class="plot-toolbar-sep"></span>
        <span class="zoom-chip" class:full={atFullRate}>
          {(viewRange[1] - viewRange[0]).toPrecision(3)} s window ·
          {drawnPoints.toLocaleString()} pts
          {atFullRate ? ' · full rate' : ' · decimated'}
        </span>
        <button class="btn-ghost" onclick={() => { setXRange(null); onViewChange?.(null) }}>Reset zoom</button>
      {/if}
      {#if !zoomable && pinZoom}
        <span class="plot-toolbar-sep"></span>
        <span class="zoom-chip" title="Kept while you stay in this category, on every tab with the same axis">
          zoom {Number(xRange[0].toPrecision(4))}–{Number(xRange[1].toPrecision(4))}
        </span>
        <button class="btn-ghost" onclick={() => { setXRange(null); onViewChange?.(null) }}>Reset zoom</button>
      {/if}
      {#if viewFetching}
        <span class="plot-toolbar-sep"></span>
        <span class="zoom-chip">loading window…</span>
      {/if}
      {#if activeTab === 'fft' && single?.df}
        <span class="plot-toolbar-sep"></span>
        <span class="zoom-chip" class:full={!single.decimated}
              title="Bin spacing of the full-length FFT: 1 / record duration. Zoom in to see every bin.">
          Δf = {single.df.toPrecision(3)} Hz ·
          {single.decimated ? 'thinned, zoom for every bin' : 'every bin shown'}
        </span>
      {/if}
      {#if overview}
        <span class="plot-toolbar-sep"></span>
        <label><input type="checkbox" checked={yLogScale}
                      onchange={(e) => setLogY(e.currentTarget.checked)} /> Log Y (PSD, FDD)</label>
      {/if}
      {#if activeTab === 'psd'}
        <span class="plot-toolbar-sep"></span>
        <span class="plot-toolbar-group">
          <span class="plot-toolbar-grouplabel">X range</span>
          <input type="number" bind:value={psdXMin} placeholder="min" class="plot-axis-input" />
          <input type="number" bind:value={psdXMax} placeholder="max" class="plot-axis-input" />
        </span>
        <span class="plot-toolbar-group">
          <span class="plot-toolbar-grouplabel">Y range</span>
          <input type="number" bind:value={psdYMin} placeholder="min" class="plot-axis-input" />
          <input type="number" bind:value={psdYMax} placeholder="max" class="plot-axis-input" />
        </span>
      {/if}
      {#if csvSupported}
        <button class="btn-ghost btn-csv" onclick={() => exportCsv()} disabled={exporting}>{exporting ? "…" : "↓ CSV"}</button>
      {:else if overlay}
        <button class="btn-ghost btn-csv" onclick={exportOverlayCsv}>↓ CSV (all pairs)</button>
      {:else if gridCsvSupported}
        <button class="btn-ghost btn-csv" onclick={exportGridCsv}>↓ CSV (all channels)</button>
      {/if}
    </div>
  {/if}

  <!-- ── explorer: one surface, and everything that reads it ── -->
  {#if explorer}
    <div class="xp-wrap">
      {#if loading}
        <div class="plot-overlay"><div class="spinner"></div><div class="plot-overlay-text">Computing…</div>{#if onStop}<button class="stop-btn" onclick={onStop} title="Force-stop: restarts the computing engine. Every computation in progress, in every tab, is dropped; the open record reloads by itself.">Stop</button>{/if}</div>
      {/if}

      <div class="xp-bar">
        <span class="xp-chip">{explorer.transform.toUpperCase()}</span>
        <span class="xp-chan">{explorer.channel}</span>
        {#if explorerRes}
          <!-- What the chosen window actually bought, rather than making you
               infer it from nperseg. -->
          <span class="xp-res">{explorerRes}</span>
        {/if}
        <span class="xp-spacer"></span>
        {#if explorerPick.time != null || explorerPick.freq != null}
          <span class="xp-pick">
            {#if explorerPick.time != null}t = {explorerPick.time.toPrecision(4)} s{/if}
            {#if explorerPick.freq != null}
              {#if explorerPick.time != null} · {/if}f = {explorerPick.freq.toPrecision(4)} Hz
            {/if}
          </span>
          <button class="btn-ghost xp-clear" onclick={clearPick}>Clear slice</button>
        {:else}
          <span class="xp-hint">Click the surface for the spectrum at that moment
            and the envelope at that frequency.</span>
        {/if}
      </div>

      {#if explorer.notice}
        <div class="xp-notice">{explorer.notice}</div>
      {/if}

      {#if explorerSpec}
        <div class="xp-plot">
          <PlotCanvas {uirev} spec={explorerSpec} height="100%" onClick={onExplorerClick} />
        </div>
      {:else}
        <div class="ov-fail">This transform returned nothing to draw.</div>
      {/if}
    </div>

  <!-- ── overview: the composed first look ── -->
  {:else if overview}
    <div class="overview-fit">
      {#if loading}
        <div class="plot-overlay"><div class="spinner"></div><div class="plot-overlay-text">Computing…</div>{#if onStop}<button class="stop-btn" onclick={onStop} title="Force-stop: restarts the computing engine. Every computation in progress, in every tab, is dropped; the open record reloads by itself.">Stop</button>{/if}</div>
      {/if}

      {#if overviewSpecs.ts}
        <ResizablePane bind:this={overviewPane} id="ov-ts" fill label="Resize time series panel">
          {#snippet children()}<PlotCanvas {uirev} spec={overviewSpecs.ts} onRelayout={onOverviewTsRelayout} />{/snippet}
        </ResizablePane>
      {:else}
        <div class="ov-fail">Time series unavailable: {overviewSpecs.tsError}</div>
      {/if}
      <div class="plot-columns" class:solo={!overviewSpecs.fdd}>
        <div class="spectrum">
          {#if overviewSpecs.psd}
            <PlotCanvas {uirev} spec={overviewSpecs.psd} />
          {:else}
            <div class="ov-fail">PSD unavailable: {overviewSpecs.psdError}</div>
          {/if}
        </div>
        {#if overviewSpecs.fdd}
          {@render divider()}
          <div class="spectrum"><PlotCanvas {uirev} spec={overviewSpecs.fdd} /></div>
        {/if}
      </div>
    </div>
    <div>
      <section class="ov-block">
        {#if overviewSpecs.fdd}
          <!-- Overview runs FDD on whatever is selected, which the user did not
               choose per-analysis. An excitation channel in the mix moves the
               peaks a long way, so say so rather than let it pass as a result. -->
          <div class="ov-note">
            FDD assumes output-only (response) channels. Ran on:
            <strong>{overviewSpecs.fddData.labels.join(', ')}</strong>.
            If any of those are excitation/force inputs, deselect them in the
            sidebar — the mode estimates will change.
          </div>
          <label class="ov-peaks-toggle"
                 title="First-pass peak picking on default thresholds. Often marks noise or misses close modes — use the FDD tab to pick modes properly.">
            <input type="checkbox" bind:checked={ovShowPeaks} />
            Show automatic peak picks (rough first pass)
          </label>
          {#if !ovShowPeaks}
            <!-- nothing: the picks are opt-in -->
          {:else if overviewSpecs.fddData?.peak_freqs?.length}
            <div class="ov-table-head">
              <span>Candidate modes — first-pass FDD peak picking</span>
              <button class="btn-ghost btn-csv"
                      onclick={() => exportCsv('fdd', overviewSpecs.fddData, 'fdd_overview.csv')}>
                ↓ CSV
              </button>
            </div>
            <div class="results-table-wrap">
              <table class="results-table">
                <thead>
                  <tr><th>Mode</th><th>Freq [Hz]</th><th>Damping [%]</th><th>SV1/SV2</th>
                    {#each overviewSpecs.fddData.labels as lbl}<th>{lbl}</th>{/each}
                  </tr>
                </thead>
                <tbody>
                  {#each overviewSpecs.fddData.peak_freqs as f, i}
                    <tr>
                      <td>{i + 1}</td>
                      <td>{(overviewSpecs.fddData.natural_freqs?.[i] ?? f).toFixed(2)}</td>
                      <td>{overviewSpecs.fddData.damping_ratios?.[i] != null
                            ? (overviewSpecs.fddData.damping_ratios[i] * 100).toFixed(2) : '—'}</td>
                      <!-- How far this peak stands clear of the second singular
                           value: the measure that separates a mode from a
                           prominent piece of noise. -->
                      <td title={dominanceLabel(overviewSpecs.fddData.peak_dominance_db?.[i])}>
                        {overviewSpecs.fddData.peak_dominance_db?.[i] != null
                          ? `${overviewSpecs.fddData.peak_dominance_db[i].toFixed(1)} dB`
                          : '—'}
                      </td>
                      {#each overviewSpecs.fddData.modes[i] ?? [] as v}<td>{v.toFixed(3)}</td>{/each}
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
            {#if fddCriteria}<div class="ov-criteria">{fddCriteria}</div>{/if}
          {:else if fddEmpty}
            <!-- An empty table is a real answer here, not a failure. Say what
                 the bar was and what usually causes nothing to clear it. -->
            <div class="ov-empty">
              <div class="ov-empty-title">{fddEmpty.headline}</div>
              <div>{fddEmpty.detail}</div>
              {#if fddCriteria}<div class="ov-criteria">{fddCriteria}</div>{/if}
            </div>
          {/if}
        {:else if overviewSpecs.fddSkipped}
          <div class="ov-note">{overviewSpecs.fddSkipped}</div>
        {:else}
          <div class="ov-fail">FDD unavailable: {overviewSpecs.fddError}</div>
        {/if}
      </section>
    </div>

  <!-- ── overlay: one reference against several channels, on one axis ── -->
  {:else if overlay}
    <ResizablePane bind:this={mainPane} id="main-plot" fill initial={420} label="Resize plot">
      {#snippet children()}
        <div class="plot-canvas-wrap">
          {#if loading}
            <div class="plot-overlay">
              <div class="spinner"></div>
              <div class="plot-overlay-text">Computing…</div>{#if onStop}<button class="stop-btn" onclick={onStop} title="Force-stop: restarts the computing engine. Every computation in progress, in every tab, is dropped; the open record reloads by itself.">Stop</button>{/if}
            </div>
          {/if}
          <PlotCanvas {uirev} spec={overlaySpec} onRelayout={X_AXIS[activeTab] ? onRelayout : null} />
        </div>
      {/snippet}
    </ResizablePane>
    {#if overlayExportError}
      <div class="ov-fail">{overlayExportError}</div>
    {/if}
    {#if overlayFailures.length}
      <div class="ov-fail">
        {overlayFailures.length} comparison{overlayFailures.length > 1 ? 's' : ''} failed:
        {overlayFailures.map(f => `${f.name} (${f.error})`).join('; ')}
      </div>
    {/if}

  <!-- ── grid: one single-channel analysis, run per channel ── -->
  {:else if grid}
    <div class="stack-scroll">
      {#if loading}
        <div class="plot-overlay"><div class="spinner"></div><div class="plot-overlay-text">Computing…</div>{#if onStop}<button class="stop-btn" onclick={onStop} title="Force-stop: restarts the computing engine. Every computation in progress, in every tab, is dropped; the open record reloads by itself.">Stop</button>{/if}</div>
      {/if}
      <div class="plot-grid">
        {#each gridSpecs as cell (cell.name)}
          <!-- Every cell binds the same height, so dragging any one keeps the
               rows aligned instead of leaving a ragged grid. -->
          <ResizablePane id="grid-cell" fill initial={270} bind:height={gridCellH}
                         label="Resize grid rows">
            {#snippet children()}
              <div class="plot-grid-cell">
                {#if cell.spec}
                  <PlotCanvas {uirev} spec={cell.spec} height="100%"
                              onRelayout={zoomable || X_AXIS[activeTab] ? (e) => onCellRelayout(cell.name, e) : null} />
                {:else}
                  <div class="ov-fail">{cell.name}: {cell.error ?? 'no result'}</div>
                {/if}
              </div>
            {/snippet}
          </ResizablePane>
        {/each}
      </div>
    </div>

  <!-- ── single result ── -->
  {:else}
    <!-- Fills the available space until dragged, then holds the height you set. -->
    <ResizablePane bind:this={mainPane} id="main-plot" fill initial={420} label="Resize plot">
      {#snippet children()}
        <div class="plot-canvas-wrap">
          {#if loading}
            <div class="plot-overlay">
              <div class="spinner"></div>
              <div class="plot-overlay-text">Computing…</div>{#if onStop}<button class="stop-btn" onclick={onStop} title="Force-stop: restarts the computing engine. Every computation in progress, in every tab, is dropped; the open record reloads by itself.">Stop</button>{/if}
            </div>
          {/if}
          {#if !plotData && !loading && !plotError}
            <div class="plot-placeholder">
              Select an analysis and press Run.
            </div>
          {/if}
          <PlotCanvas {uirev}
            spec={mainSpec} linkedCursor={comparing}
            height={panels.length ? `max(100%, ${panels.length * 130}px)` : undefined}
            onRelayout={VIEW_TABS.has(activeTab) || X_AXIS[activeTab] ? onRelayout : null}
            onSelected={bandPick ? onSelected : null}
            onClick={activeTab === 'fdd' ? onFddPlotClick : canMeasure && measuring ? markPoint : null}
          />
        </div>
      {/snippet}
    </ResizablePane>


    {#if linkActive}
      <section class="linked-spectra" aria-label="Linked spectra">
        <div class="interval">
          <strong>{interval}</strong>
          {#if spectraError}<span role="alert">{spectraError}</span>
          {:else if spectraPending}Updating spectra...
          {:else if spectra}
            Hann &middot; FFT spacing {Number(spectra.fft.df.toPrecision(4))} Hz
            &middot; Welch {spectra.nperseg} samples
            {#if !xRange} &middot; Drag across the waveform to select a range.{/if}
            {#if normalizeSignals} Spectra use unnormalized amplitudes.{/if}
          {/if}
        </div>
        <div class="spectra-grid plot-columns" class:updating={spectraPending}>
          {#each linkedPlots as spec, idx}
            {#if idx === 1}{@render divider()}{/if}
            <div class="spectrum">
              <PlotCanvas {spec} uirev={spectra.interval} height="100%" />
            </div>
          {/each}
        </div>
      </section>
    {/if}

    <!-- spectrum from the autocorrelation, sharing the frequency axis -->
    {#if btSpec}
      <ResizablePane id="bt-pane" initial={260} label="Resize spectrum panel">
        {#snippet children()}
          <PlotCanvas {uirev} spec={btSpec} height="100%" />
        {/snippet}
      </ResizablePane>
    {/if}

    <!-- phase panel -->
    {#if phaseSpec}
      <div class="plot-phase-pane">
        <PlotCanvas {uirev} spec={phaseSpec} />
      </div>
    {/if}

    <!-- FDD: singular vectors at frequencies picked off the plot -->
  {#if activeTab === 'fdd' && single?.freqs}
    <div class="sv-panel">
      <div class="sv-bar">
        <span class="sv-title">Mode shapes at picked frequencies</span>
        <span class="plot-toolbar-grouplabel">
          click the plot to pick{fddVectors?.df ? ` · resolution ${fddVectors.df.toPrecision(3)} Hz` : ''}
        </span>
        <span class="plot-toolbar-sep"></span>
        <span class="plot-toolbar-grouplabel">vectors</span>
        <input type="number" bind:value={fddNVec} min="1" max="12" class="plot-axis-input"
               aria-label="How many singular vectors" />
        <button class="btn-ghost" onclick={() => onFddRun?.()}
                disabled={fddBusy || fddPicks.length === 0}>
          {fddBusy ? 'Working…' : 'Get shapes'}
        </button>
        {#if fddPicks.length}
          <button class="btn-ghost" onclick={() => onFddClear?.()}>Clear</button>
        {/if}
        {#if fddVectors}
          <span class="plot-toolbar-sep"></span>
          <span class="seg">
            <button class="seg-btn" class:on={svForm === 'signed'}
                    onclick={() => svForm = 'signed'}
                    title="Signed real value — the usual way a mode shape is written. The sign says in-phase or out-of-phase.">
              Signed
            </button>
            <button class="seg-btn" class:on={svForm === 'polar'}
                    onclick={() => svForm = 'polar'}
                    title="Magnitude and phase in degrees. Needed when phases are not near 0 or 180, where a single signed number would hide the phase.">
              Mag ∠ phase
            </button>
          </span>
          <span class="plot-toolbar-sep"></span>
          <span class="seg">
            <button class="seg-btn" class:on={svLayout === 'byVector'}
                    onclick={() => svLayout = 'byVector'}
                    title="Channels down the side, one column per singular vector — how a mode shape is normally written">
              Vectors as columns
            </button>
            <button class="seg-btn" class:on={svLayout === 'long'}
                    onclick={() => svLayout = 'long'}
                    title="One row per frequency and vector — easier to filter or pivot in a spreadsheet">
              One row each
            </button>
          </span>
        {/if}
        {#if svTable}
          <button class="btn-ghost" onclick={copySvTable}>{svCopied ? 'Copied' : 'Copy table'}</button>
        {/if}
      </div>

      {#if fddPicks.length}
        <div class="sv-picks">
          {#each fddPicks as f, i}
            <button class="sv-chip" onclick={() => onFddUnpick?.(i)} title="Remove">
              {f.toPrecision(5)} Hz ×
            </button>
          {/each}
        </div>
      {:else}
        <div class="sv-hint">
          No frequencies picked yet. Click anywhere on the singular-value curves —
          a peak, or a frequency the automatic picker missed.
        </div>
      {/if}

      {#if fddError}
        <div class="error">{fddError}</div>
      {/if}

      {#if svBars.length}
        <div class="sv-bars">
          {#each svBars as b (b.freq)}
            <div class="sv-bar-cell">
              <PlotCanvas {uirev} spec={b.spec} height="100%" />
            </div>
          {/each}
        </div>
      {/if}

      {#if fddVectors}
        <div class="sv-table-wrap">
          {#if svLayout === 'byVector'}
            <table class="results-table sv-table">
              <thead>
                <tr>
                  <th class="sv-rowhead">Channel</th>
                  {#each svColumns as c}
                    <th>{c.freq.toPrecision(5)} Hz<br /><span class="sv-sub">SV{c.sv}</span></th>
                  {/each}
                </tr>
                <tr>
                  <th class="sv-rowhead sv-sub">&sigma;</th>
                  {#each svColumns as c}
                    <th class="sv-sub">{c.sigma.toExponential(2)}</th>
                  {/each}
                </tr>
              </thead>
              <tbody>
                {#each fddVectors.labels as lab, ci}
                  <tr>
                    <td class="sv-rowhead">{lab}</td>
                    {#each svColumns as c}
                      <td>{svCell(c, ci)}</td>
                    {/each}
                  </tr>
                {/each}
              </tbody>
            </table>
          {:else}
            <table class="results-table sv-table">
              <thead>
                <tr>
                  <th>Freq [Hz]</th><th>SV</th><th>&sigma;</th>
                  {#each fddVectors.labels as l}<th>{l}</th>{/each}
                </tr>
              </thead>
              <tbody>
                {#each svColumns as c}
                  <tr>
                    <td>{c.freq.toPrecision(6)}</td>
                    <td>SV{c.sv}</td>
                    <td>{c.sigma.toExponential(3)}</td>
                    {#each c.magnitude as _m, ci}
                      <td>{svCell(c, ci)}</td>
                    {/each}
                  </tr>
                {/each}
              </tbody>
            </table>
          {/if}
        </div>
        {#if svComplexWarn}
          <div class="sv-warn">
            A channel sits {svComplexWarn.toFixed(0)}° away from 0 or 180°, so this
            shape is genuinely complex and a signed number cannot represent it.
            Read it as Mag ∠ phase.
          </div>
        {/if}
        <div class="sv-hint">
          {#if svForm === 'signed'}
            Signed real value. Each vector is rotated so its largest channel is real
            and positive, so the sign says whether a channel moves with that one or
            against it.
          {:else}
            Magnitude ∠ phase in degrees. Each vector is rotated so its largest
            channel is real and positive, so two shapes can be compared rather than
            differing by an arbitrary phase.
          {/if}
          Copy gives tab-separated text, ready to paste into a spreadsheet.
        </div>
      {/if}
    </div>
  {/if}

  <!-- random decrement: one row per trigger level, so the comparison is numeric -->
  {#if activeTab === 'random_decrement' && single?.levels}
    <div class="sv-panel">
      <div class="sv-bar">
        <span class="sv-title">Per trigger level</span>
        <span class="plot-toolbar-grouplabel">
          record sd {single.sd.toPrecision(3)} · trigger on {single.condition.replace(/_/g, ' ')}
        </span>
      </div>
      <div class="sv-table-wrap">
        <table class="results-table sv-table">
          <thead>
            <tr>
              <th class="sv-rowhead">Level</th><th>Segments</th><th>Damping</th>
              <th>fn [Hz]</th><th>R&sup2;</th><th>Peak</th>
            </tr>
          </thead>
          <tbody>
            {#each single.levels as l}
              <tr>
                <td class="sv-rowhead">{l.level_sd.toFixed(1)} sd</td>
                {#if l.error}
                  <td colspan="5" style="text-align:left;color:var(--warning)">{l.error}</td>
                {:else}
                  <td class:mi-warn={l.n_segments < 100}>{l.n_segments.toLocaleString()}</td>
                  <td>{l.zeta_pct !== undefined ? l.zeta_pct.toFixed(3) + '%' : '—'}</td>
                  <td>{l.fn !== undefined ? l.fn.toPrecision(5) : '—'}</td>
                  <td>{l.r_squared !== undefined ? l.r_squared.toFixed(4) : '—'}</td>
                  <td>{l.peak.toPrecision(3)}</td>
                {/if}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <div class="sv-hint">
        For a linear system the normalised signatures coincide and the damping
        column is flat. Separation, or damping that trends with level, means the
        response depends on amplitude. A level with under 100 segments has not
        averaged its random part away and should not be read as evidence either
        way.
      </div>
    </div>
  {/if}

  <!-- FRF: coherence is what says whether the curve above is worth reading -->
  {#if activeTab === 'frf' && single?.freqs}
    <div class="sv-panel">
      <div class="sv-bar">
        <span class="sv-title">Quality</span>
        <span class="plot-toolbar-grouplabel">
          {single.mode === 'mimo'
            ? 'multiple coherence, and how well the inputs can be told apart'
            : 'coherence — where this is near 1, the estimator choice does not matter'}
        </span>
      </div>
      <div class="mi-facts">
        {#if single.mode === 'mimo'}
          {@const mc = single.multiple_coherence}
          {@const cond = single.input_condition}
          {@const mean = mc.reduce((a, b) => a + b, 0) / mc.length}
          {@const medCond = [...cond].sort((a, b) => a - b)[Math.floor(cond.length / 2)]}
          <span>multiple coherence <b>{mean.toFixed(3)}</b> mean</span>
          <span>input condition <b>{medCond.toFixed(1)}</b> median</span>
          <span><b>{single.n_segments}</b> segments</span>
          {#if medCond > 100}
            <span class="mi-warn">
              The inputs are too alike to separate — only their combined effect is
              identifiable, and coherence will not tell you that.
            </span>
          {/if}
        {:else}
          {@const c = single.coherence}
          {@const mean = c.reduce((a, b) => a + b, 0) / c.length}
          <span>mean coherence <b>{mean.toFixed(3)}</b></span>
          <span>estimator <b>{single.estimator}</b></span>
        {/if}
      </div>
    </div>
  {/if}

  <!-- log decrement: the numbers, and the caveat that matters -->
  {#if activeTab === 'log_decrement' && single?.zeta !== undefined}
    <div class="sv-panel">
      <div class="sv-bar"><span class="sv-title">Damping from the decay</span></div>
      <div class="mi-facts">
        <span>damping ratio <b>{single.zeta_pct.toFixed(3)}%</b></span>
        <span>log decrement <b>{single.delta.toPrecision(4)}</b></span>
        <span>damped <b>{single.fd.toPrecision(5)} Hz</b></span>
        <span>undamped <b>{single.fn.toPrecision(5)} Hz</b></span>
        <span>peaks fitted <b>{single.n_peaks_used}</b></span>
        <span>R&sup2; <b>{single.r_squared.toFixed(4)}</b></span>
        {#if single.source_info?.n_segments}
          <span>segments averaged <b>{single.source_info.n_segments.toLocaleString()}</b></span>
          <span>trigger <b>{single.source_info.trigger_level_sd.toFixed(1)} sd</b></span>
        {/if}
      </div>
      <div class="mi-note">
        {#if single.source === 'random_decrement' && single.source_info?.n_segments < 100}
          Only {single.source_info.n_segments} segments were averaged. The random
          part of the response has not cancelled at that count, so the signature
          is still partly noise — lower the trigger level or use a longer record.
        {:else if single.r_squared < 0.95}
          R&sup2; is low, so the decay is not a single clean mode — two close modes
          beat rather than decay, and this number should not be reported.
        {:else}
          A high R&sup2; is not on its own proof: check the peak count against the
          cycles you can see in the record. A good fit through the wrong peaks
          looks identical.
        {/if}
      </div>
    </div>
  {/if}

  <!-- error spectrum: the headline number, and what would make it a lie -->
  {#if activeTab === 'predictability' && single?.mode === 'error'}
    <div class="sv-panel">
      <div class="sv-bar">
        <span class="sv-title">{single.target} explained by {single.predictors.join(', ')}</span>
      </div>
      <div class="mi-facts">
        <span>unexplained <b>{(100 * single.unexplained_fraction).toPrecision(3)}%</b></span>
        <span>residual variance <b>{single.unexplained_variance.toPrecision(3)}</b></span>
        <span>bias floor <b>{single.bias_floor.toFixed(3)}</b></span>
        <span>segments <b>{single.n_segments}</b></span>
        <span>predictors <b>{single.predictors.length}</b></span>
      </div>
      <div class="mi-note">
        {#if single.notes?.length}
          {single.notes[0]}
        {:else if single.unexplained_fraction > 0.2}
          A fifth of the target is unaccounted for. Before concluding the sensors
          cannot do the job, lengthen nperseg: too coarse a resolution smears
          sharp peaks and notches and invents a residual that is not there,
          worst exactly where the target carries the most power.
        {:else}
          The coherence curve and this one describe the same failure. Where they
          disagree, trust this one: a band where coherence collapses costs
          nothing if there is no power in it. Both conflate measurement noise,
          unmeasured inputs and nonlinearity, and neither can separate them.
        {/if}
      </div>
    </div>
  {/if}

  <!-- mutual information: the number is meaningless without its null -->
  {#if activeTab === 'mutual_info' && single?.significance}
    <div class="sv-panel">
      <div class="sv-bar"><span class="sv-title">How to read this</span></div>
      <div class="mi-note">{single.significance.interpretation}</div>
      <div class="mi-facts">
        <span><b>{single.significance.n_samples.toLocaleString()}</b> samples</span>
        <span><b>{single.significance.n_surrogates}</b> surrogates ({single.significance.method})</span>
        <span>k = <b>{single.significance.k}</b></span>
        <span>null mean <b>{single.significance.null_mean.toPrecision(3)}</b></span>
        <span>null 95th <b>{single.significance.null_p95.toPrecision(3)}</b></span>
      </div>
    </div>
  {/if}

  <!-- normality indicators, with the library's own interpretation of each -->
  {#if normalitySignals}
    <div class="results-table-wrap" style="max-height:260px">
      {#each normalitySignals as sg}
        <div class="norm-block">
          <div class="norm-head">{sg.name}</div>
          <div class="norm-summary">{sg.normality.summary}</div>
          {#each ['skewness','excess_kurtosis','dagostino_k2','jarque_bera','anderson_darling','shapiro_wilk'] as key}
            {#if sg.normality[key]}
              <div class="norm-row">
                <span class="norm-key">{key.replace(/_/g, ' ')}</span>
                <span class="norm-val">
                  {sg.normality[key].value !== undefined
                    ? Number(sg.normality[key].value).toPrecision(4)
                    : (sg.normality[key].statistic !== undefined
                        ? `stat ${Number(sg.normality[key].statistic).toPrecision(4)}`
                        : '')}
                  {#if sg.normality[key].pvalue !== undefined && sg.normality[key].pvalue !== null}
                    · p {Number(sg.normality[key].pvalue) < 1e-4
                          ? Number(sg.normality[key].pvalue).toExponential(1)
                          : Number(sg.normality[key].pvalue).toFixed(4)}
                  {/if}
                </span>
                <span class="norm-note">{sg.normality[key].interpretation}</span>
              </div>
            {/if}
          {/each}
        </div>
      {/each}
    </div>
  {/if}

  <!-- peaks results table -->
    {#if activeTab === 'peaks' && single?.peak_freqs?.length}
      <div class="results-table-wrap">
        <table class="results-table">
          <thead>
            <tr><th>#</th><th>Freq [Hz]</th><th>Amplitude</th><th>Prominence</th><th>BW [Hz]</th><th>Q</th></tr>
          </thead>
          <tbody>
            {#each single.peak_freqs as f, i}
              <tr>
                <td>{i + 1}</td>
                <td>{f.toFixed(2)}</td>
                <td>{single.peak_values[i]?.toPrecision(4)}</td>
                <td>{single.prominences[i]?.toPrecision(3)}</td>
                <td>{single.bandwidths[i]?.toFixed(2) ?? '—'}</td>
                <td>{single.q_factors[i]?.toFixed(1) ?? '—'}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}

    <!-- FDD results table + mode shapes -->
    {#if activeTab === 'fdd' && single?.peak_freqs?.length}
      <div class="results-table-wrap">
        <table class="results-table">
          <thead>
            <tr><th>Mode</th><th>Freq [Hz]</th><th>Damping [%]</th><th>SV1/SV2</th>
              {#each single.labels as lbl}<th>{lbl}</th>{/each}
            </tr>
          </thead>
          <tbody>
            {#each single.peak_freqs as f, i}
              <tr>
                <td>{i + 1}</td>
                <td>{(single.natural_freqs?.[i] ?? f).toFixed(2)}</td>
                <td>{single.damping_ratios?.[i] != null ? (single.damping_ratios[i] * 100).toFixed(2) : '—'}</td>
                <td title={dominanceLabel(single.peak_dominance_db?.[i])}>
                  {single.peak_dominance_db?.[i] != null
                    ? `${single.peak_dominance_db[i].toFixed(1)} dB` : '—'}
                </td>
                {#each single.modes[i] ?? [] as v}
                  <td>{v.toFixed(3)}</td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      {#if singleFddCriteria}<div class="ov-criteria">{singleFddCriteria}</div>{/if}
    {:else if activeTab === 'fdd' && singleFddEmpty}
      <div class="ov-empty">
        <div class="ov-empty-title">{singleFddEmpty.headline}</div>
        <div>{singleFddEmpty.detail}</div>
        {#if singleFddCriteria}<div class="ov-criteria">{singleFddCriteria}</div>{/if}
      </div>
    {/if}
  {/if}

</div>

<style>
  .plot-wrap > :global(.pane-outer.filling) { min-height:180px }
  .overview-fit { display:flex; flex-direction:column; flex:1 0 385px; position:relative }
  .overview-fit > :global(.pane-outer.filling) { min-height:185px }
  .linked-spectra { display:flex; flex-direction:column; flex:1 0 0; min-height:210px;
    border-top:1px solid var(--border); background:var(--bg-panel) }
  .plot-columns { flex:1 0 0; display:grid; min-height:180px;
    grid-template-columns: minmax(0,calc(var(--split) - 4px)) 8px minmax(0,1fr);
    grid-template-rows:minmax(0,1fr) }
  .plot-columns.solo { grid-template-columns:minmax(0,1fr) }
  .spectrum { min-height:0; min-width:0; position:relative }
  .divider { touch-action:none; cursor:ew-resize; background:var(--border); position:relative }
  .divider::after { content:''; position:absolute; inset:42% 3px; background:var(--text-muted) }
  .divider:hover, .divider:focus-visible { background:var(--accent) }
  .narrow .divider { display:none }
  .narrow .plot-columns:not(.solo) { grid-template-columns:1fr; grid-template-rows:repeat(2,minmax(185px,1fr)); min-height:370px }
  .narrow .linked-spectra { min-height:415px }
  .narrow .overview-fit { flex-basis:570px }
  .plot-wrap:has(:global(.figure-frame.focused)) { overflow:hidden }
  .plot-wrap > :global(.pane-outer:not(.filling)) { min-height:auto }
  .interval { padding:7px 12px; font-size:12px; color:var(--text-secondary) }
  .interval strong { color:var(--accent-text); margin-right:12px }
  .interval [role=alert] { color:var(--warning) }
  .spectra-grid.updating { visibility:hidden; }
  .comparing > :global(.pane-outer),
  .comparing > :global(.pane-outer) > :global(.pane) {
    min-height: 300px;
  }

  /* ── explorer ─────────────────────────────────────────────────────────── */
  /* One tall figure rather than a stack of panes: the panels only mean
     anything next to each other, so they resize together. */
  /* The tab row can wrap. Keep the Explorer axes large enough to draw
     and let the existing plot scroller handle shorter workspaces. */
  .xp-wrap { display: flex; flex-direction: column; flex: 1 0 auto; position: relative; }
  .xp-plot { flex: 1 0 230px; min-height: 230px; }
  .xp-bar {
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    padding: 4px 8px; font-size: 11px; color: var(--text-muted);
    border-bottom: 1px solid var(--border);
  }
  .xp-spacer { flex: 1 1 auto; }
  .xp-chip {
    font-weight: 600; color: var(--accent);
    letter-spacing: .06em;
  }
  .xp-chan { color: var(--text-secondary); }
  .xp-res { font-variant-numeric: tabular-nums; }
  .xp-pick { color: var(--danger); font-variant-numeric: tabular-nums; }
  .xp-hint { font-style: italic; opacity: .8; }
  .xp-clear { font-size: 11px; padding: 1px 8px; }
  .xp-notice {
    padding: 5px 8px; font-size: 11px;
    color: var(--warning); border-bottom: 1px solid var(--border);
  }
  /* Overview and the grid size to their content and let .plot-wrap do the
     scrolling — a nested scroller here would give the page two scrollbars and
     trap the wheel inside the inner one. */
  .stack-scroll {
    position: relative;
    display:flex; flex-direction:column; min-height:0; flex:1;
    padding: 4px 2px 12px;
  }
  .ov-block {
    margin-bottom: 14px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 12px;
  }
  .ov-block:last-child { border-bottom: none; margin-bottom: 0; }
  .ov-table-head {
    display: flex; align-items: center; justify-content: space-between;
    font-size: 12px; color: var(--text-secondary);
    margin: 8px 2px 4px;
  }
  .ov-note, .ov-fail {
    font-size: 12px; padding: 14px 10px;
    color: var(--text-muted);
  }
  .ov-fail { color: var(--danger); }
  .ov-peaks-toggle {
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 12px; color: var(--text-secondary);
    margin: 0 10px 6px; cursor: pointer;
  }

  /* The bar a mode table was held to. Deliberately attached to the table
     rather than hidden in a settings panel: a list of modes is unreadable
     without knowing what was required to get on it. */
  .ov-criteria {
    font-size: 11px;
    color: var(--text-muted);
    margin: 5px 2px 0;
    font-variant-numeric: tabular-nums;
  }

  /* Nothing qualified — an answer, not a failure, so it is styled as a note
     rather than in the error colour. */
  .ov-empty {
    font-size: 12px;
    color: var(--text-muted);
    padding: 12px 10px;
    background: color-mix(in srgb, var(--text-muted) 6%, transparent);
    border-radius: var(--radius);
    line-height: 1.55;
  }
  .ov-empty-title {
    font-weight: 600;
    color: var(--text-secondary);
    margin-bottom: 3px;
  }

  .plot-grid:has(:global(.pane-outer:not(.filling))) { flex:none; grid-auto-rows:auto }
  .plot-grid {
    display: grid;
    flex:1;
    grid-auto-rows:minmax(200px,1fr);
    grid-template-columns: repeat(auto-fit, minmax(min(330px,100%), 1fr));
    gap: 10px;
  }
  .prov-chip {
    font-size: 11px;
    padding: 1px 7px;
    border-radius: 999px;
    border: 1px solid var(--border);
    color: var(--text-muted);
    white-space: nowrap;
  }
  /* Active preprocessing is a caveat on every number read off the plot, so it
     is tinted rather than left to blend into the rest of the toolbar. */
  .prov-chip.on {
    color: var(--warning);
    border-color: var(--warning);
  }

  .seg {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    overflow: hidden;
  }
  .seg-btn {
    font: inherit;
    font-size: 11px;
    padding: 2px 9px;
    border: none;
    background: transparent;
    color: var(--text-secondary);
    cursor: pointer;
    transition: background var(--transition), color var(--transition);
  }
  .seg-btn + .seg-btn { border-left: 1px solid var(--border); }
  .seg-btn:hover { background: var(--bg-hover); }
  .seg-btn.on { background: var(--accent); color: var(--accent-contrast); }
  .seg-btn:disabled { opacity: .45; cursor: default; }
  .seg-btn:disabled:hover { background: transparent; }
  /* The pick toggle stands alone rather than inside a .seg group. */
  .pick-btn {
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
  }

  .zoom-chip {
    font-size: 11px;
    color: var(--text-muted);
    white-space: nowrap;
  }
  .zoom-chip.full { color: var(--success); }

  .plot-grid-cell {
    height: 100%;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    overflow: hidden;
  }
</style>
