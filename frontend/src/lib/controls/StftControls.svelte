<script>
  import { paramsFor, remember } from '../paramStore.svelte.js'
  import { onMount } from 'svelte'
  let { signalCol, loading, runAnalysis, autoRun = false} = $props()
  // Settings persist across tab switches; see paramStore.
  const kept = paramsFor('stft', {
    window_: 'hann',
    nperseg: 256,
    noverlap: null,
  })
  let window_ = $state(kept.window_)
  let nperseg = $state(kept.nperseg)
  let noverlap = $state(kept.noverlap)
  function run() {
    runAnalysis('/api/timefreq/stft', {
      signal_col: signalCol,
      window: window_,
      nperseg,
      noverlap: noverlap || undefined,
    })
  }

  // Opening the tab computes with the current settings; the Run button is for
  // re-running after a change. Guarded so an expensive tab can opt out.
  onMount(() => { if (autoRun) run() })

  $effect(() => remember(kept, { window_, nperseg, noverlap }))
</script>

<div class="field">
  <label for="stftcontrols-window_">Window</label>
  <select id="stftcontrols-window_" bind:value={window_}>
    <option>hann</option><option>hamming</option><option>blackman</option><option>flattop</option><option>boxcar</option>
  </select>
</div>
<div class="field">
  <label for="stftcontrols-nperseg">nperseg</label>
  <input id="stftcontrols-nperseg" type="number" bind:value={nperseg} min="16" step="1" />
</div>
<div class="field">
  <label for="stftcontrols-noverlap">noverlap (blank=75%)</label>
  <input id="stftcontrols-noverlap" type="number" bind:value={noverlap} min="0" placeholder="auto" style="width:80px" />
</div>
<button class="btn btn-primary" onclick={run} disabled={loading}>
  {loading ? 'Running…' : 'Run STFT'}
</button>
