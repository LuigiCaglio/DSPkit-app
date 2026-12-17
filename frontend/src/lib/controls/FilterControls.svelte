<script>
  import { paramsFor, remember } from '../paramStore.svelte.js'
  import { onMount } from 'svelte'
  let { signalCol, loading, runAnalysis, autoRun = false} = $props()
  // Settings persist across tab switches; see paramStore.
  const kept = paramsFor('filter', {
    filterType: 'lowpass',
    cutoff: 100,
    low: 50,
    high: 200,
    freq: 60,
    order: 4,
    zeroPhase: true,
  })
  let filterType = $state(kept.filterType)
  let cutoff = $state(kept.cutoff)
  let low = $state(kept.low)
  let high = $state(kept.high)
  let freq = $state(kept.freq)
  let order = $state(kept.order)
  let zeroPhase = $state(kept.zeroPhase)
  const NEEDS_CUTOFF  = new Set(['lowpass', 'highpass'])
  const NEEDS_LOWHIGH = new Set(['bandpass', 'bandstop'])
  const NEEDS_FREQ    = new Set(['notch'])

  function run() {
    const extra = { signal_col: signalCol, filter_type: filterType, order, zero_phase: zeroPhase }
    if (NEEDS_CUTOFF.has(filterType))  extra.cutoff = cutoff
    if (NEEDS_LOWHIGH.has(filterType)) { extra.low = low; extra.high = high }
    if (NEEDS_FREQ.has(filterType))    extra.freq = freq
    runAnalysis('/api/filter/apply', extra)
  }

  // Opening the tab computes with the current settings; the Run button is for
  // re-running after a change. Guarded so an expensive tab can opt out.
  onMount(() => { if (autoRun) run() })

  $effect(() => remember(kept, { filterType, cutoff, low, high, freq, order, zeroPhase }))
</script>

<div class="field">
  <label for="filtercontrols-filterType">Filter type</label>
  <select id="filtercontrols-filterType" bind:value={filterType}>
    <option value="lowpass">Low-pass</option>
    <option value="highpass">High-pass</option>
    <option value="bandpass">Band-pass</option>
    <option value="bandstop">Band-stop</option>
    <option value="notch">Notch</option>
  </select>
</div>

{#if NEEDS_CUTOFF.has(filterType)}
  <div class="field">
    <label for="filtercontrols-cutoff">Cutoff (Hz)</label>
    <input id="filtercontrols-cutoff" type="number" bind:value={cutoff} min="0.01" step="1" />
  </div>
{/if}
{#if NEEDS_LOWHIGH.has(filterType)}
  <div class="field">
    <label for="filtercontrols-low">Low (Hz)</label>
    <input id="filtercontrols-low" type="number" bind:value={low} min="0.01" step="1" />
  </div>
  <div class="field">
    <label for="filtercontrols-high">High (Hz)</label>
    <input id="filtercontrols-high" type="number" bind:value={high} min="0.01" step="1" />
  </div>
{/if}
{#if NEEDS_FREQ.has(filterType)}
  <div class="field">
    <label for="filtercontrols-freq">Notch freq (Hz)</label>
    <input id="filtercontrols-freq" type="number" bind:value={freq} min="0.01" step="1" />
  </div>
{/if}

<div class="field">
  <label for="filtercontrols-order">Order</label>
  <input id="filtercontrols-order" type="number" bind:value={order} min="1" max="16" step="1" style="width:60px" />
</div>
<div class="checkbox-row">
  <input type="checkbox" id="zero-phase" bind:checked={zeroPhase} />
  <label for="zero-phase" style="margin:0">Zero-phase</label>
</div>
<button class="btn btn-primary" onclick={run} disabled={loading}>
  {loading ? 'Running…' : 'Apply Filter'}
</button>
