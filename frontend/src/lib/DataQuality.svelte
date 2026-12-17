<script>
  import { timing, spectrumLimits } from './quality.js'
  let { session, timeCol, orientation, headerRow, signalCols, rate, source, steps, target, review = $bindable(false) } = $props()
  let report = $state(null)
  let status = $state('')
  let candidate = $derived(timeCol >= 0 ? timeCol : session.detected?.time_col_rejected?.col ?? -1)
  let limits = $derived(spectrumLimits(rate, session.n_samples, target))
  const fmt = n => Number(n.toPrecision(5)).toLocaleString('en-US', {maximumSignificantDigits:5})
  $effect(() => {
    report = null
    const cols = [...new Set([candidate, ...signalCols].filter(i => i >= 0))]
    if (!cols.length) { status = 'Select a channel to check.'; return }
    // Bound the extra JSON allocation even for very wide recordings.
    const n = Math.min(session.n_samples, Math.floor(400000 / (cols.length + 1)))
    if (n < 3) { status = 'Too few samples to check.'; return }
    const fd = new FormData()
    // Request timestamps as values on a synthetic sample index, so duplicates
    // and backward jumps survive the request without deriving an invalid fs.
    const fields = {session_id:session.session_id, orientation, header_row:headerRow,
      time_col:-1, fs:1, signal_cols:JSON.stringify(cols), include_raw:false, max_points:0}
    for (const [k,v] of Object.entries(fields)) fd.set(k,String(v))
    const controller = new AbortController()
    status = 'Checking original samples...'
    const timer = setTimeout(async () => {
      try {
        const res = await fetch('/api/signal/timeseries?win_unit=samples&win_end='+n,
          {method:'POST', body:fd, signal:controller.signal})
        if (!res.ok) throw Error()
        const data = await res.json()
        if (controller.signal.aborted) return
        if (data.decimated || data.signals.length !== cols.length) throw Error()
        const issues = []
        let clock = null
        data.signals.forEach(({name,signal_proc:v},i) => {
          if (v.length !== n) throw Error()
          if (cols[i] === candidate) { clock = timing(v); return }
          let bad = 0, constant = true
          for (const x of v) {
            if (!Number.isFinite(x)) bad++
            if (x !== v[0]) constant = false
          }
          if (bad) issues.push(name+' \u00b7 '+bad+' missing or non-finite values')
          else if (constant) issues.push(name+' \u00b7 constant signal')
        })
        if (clock) {
          if (clock.invalid) issues.push(clock.invalid+' invalid timestamps')
          if (clock.repeated) issues.push(clock.repeated+' repeated timestamps')
          if (clock.reversed) issues.push(clock.reversed+' backward time steps')
          if (clock.irregular) issues.push(clock.irregular+(clock.irregular === 1 ? ' interval deviates' : ' intervals deviate')+' by more than 1% from the median.')
          if (clock.missing) issues.push('Estimated missing samples: '+clock.missing+'.')
          if (clock.intervals < 2) issues.push('Too few increasing timestamps.')
        }
        report = {clock, issues, n}
        status = ''
      } catch {
        if (!controller.signal.aborted) status = 'Sample check unavailable.'
      }
    },180)
    return () => { clearTimeout(timer); controller.abort() }
  })
  let warn = $derived(!!report?.issues.length || timeCol < 0 || !limits || !!status || report?.n < session.n_samples)
  $effect(() => { review = warn && !status.startsWith('Checking') })
</script>

<section aria-label="Data quality" class:warn>
  <details class="report" open>
  <summary>Data quality <span>{status.startsWith('Checking') ? 'Pending' : warn ? 'Review' : 'Checked'}</span></summary>
  {#if limits}
    <div class="metrics">
      <div>Output Nyquist<b>{fmt(limits.nyquist)} Hz</b></div>
      <div>FFT bin spacing<b>{fmt(limits.spacing)} Hz</b></div>
    </div>
  {:else}
    <strong>Check sample rate and record length.</strong>
  {/if}
  <p aria-live="polite">{status}</p>
  {#if report}
    <p>{report.n < session.n_samples ? 'First ' : 'All '}{report.n.toLocaleString()} rows &middot; selected inputs</p>
    {#if timeCol < 0}
      <p>Rate {source}. No active time column.</p>
      {#if candidate >= 0}<p>Timing check on rejected candidate {session.column_names[candidate]}.</p>{/if}
    {/if}
    {#if report.clock && report.clock.median > 0}
      <p>Median step {fmt(report.clock.median * 1000)} ms</p>
    {/if}
    {#each report.issues as issue}<strong>{issue}</strong>{/each}
    {#if report.issues.length}
      <p>Check source rows before interpreting spectra. FFT assumes uniform timing.</p>
    {:else if timeCol >= 0}
      <p>No timing deviations above 1% detected.</p>
    {/if}
  {/if}
  {#if limits?.cutoff}<p>Anti-alias low-pass at {fmt(limits.cutoff)} Hz before downsampling.</p>{/if}
  {#if limits?.up}<strong>Upsampling adds no measured content above {fmt(rate/2)} Hz.</strong>{/if}
  <details>
    <summary>Frequency limits</summary>
    <p>Input FFT spacing uses the full untrimmed record (fs / N). Shorter segments widen spacing. Window choice affects which peaks can be separated.</p>
    <p>Frequencies above the recording Nyquist limit{limits ? ' ('+fmt(rate/2)+' Hz)' : ''} can alias into the signal. Check acquisition filtering. Samples alone cannot rule out aliasing.</p>
  </details>
  <div class="chain">Preprocessing &middot; {steps.length || 'Off'}</div>
  {#if steps.length}<ol>{#each steps as step}<li>{step}</li>{/each}</ol>{/if}
  </details>
</section>

<style>
  section{margin:10px 12px;padding:12px;background:var(--bg-panel);border:1px solid var(--border);border-radius:9px;color:var(--text-secondary);font-size:12px;line-height:1.5;overflow-wrap:anywhere}
  .metrics{display:flex;justify-content:space-between;align-items:center;gap:8px}
  .report > summary,b{color:var(--text-primary);font-weight:600;font-size:14px}
  span{font-size:11px;color:var(--success)}
  .warn span,strong{color:var(--warning)}
  .metrics{margin:10px 0;font-size:11px;justify-content:start}
  .metrics div{flex:1}
  b,strong{display:block;font-variant-numeric:tabular-nums}
  strong,p:not(:empty){margin-top:4px}
  summary{cursor:pointer;color:var(--accent-text);margin-top:7px}
  .chain{border-top:1px solid var(--border);padding-top:8px;margin-top:9px;color:var(--text-primary)}
  ol{padding-left:18px}
  li::marker{color:var(--accent-text)}
  .report > summary{margin:0}
  .report > summary span{float:right}
</style>
