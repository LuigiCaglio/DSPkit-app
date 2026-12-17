<script>
  import { paramsFor, remember } from '../paramStore.svelte.js'
  import { onMount } from 'svelte'
  let { splitView = $bindable(false), loading, runAnalysis, autoRun = false } = $props()

  const kept = paramsFor('timeseries', { showOriginal: true })
  let showOriginal = $state(kept.showOriginal ?? true)
  let mode = $derived(!showOriginal ? 'Processed' : splitView ? 'Compare' : 'Overlay')
  let help = $state(null)

  function openHelp(button) {
    const rect = button.getBoundingClientRect()
    help = {
      left: Math.max(8, Math.min(rect.left, window.innerWidth - 296)),
      top: rect.bottom + 160 < window.innerHeight ? rect.bottom + 6 : Math.max(8, rect.top - 160)
    }
  }

  function choose(view) {
    const raw = view !== 'Processed'
    const reload = raw !== showOriginal
    splitView = view === 'Compare'
    showOriginal = raw
    if (reload) run()
  }

  function run() {
    runAnalysis('/api/signal/timeseries', { include_raw: showOriginal })
  }

  // Opening the tab computes with the current settings; the Run button is for
  // re-running after a change. Guarded so an expensive tab can opt out.
  onMount(() => {
    splitView = showOriginal && kept.splitView === true
    if (autoRun) run()
  })
  $effect(() => remember(kept, { showOriginal, splitView }))
</script>

<svelte:window onresize={() => help = null} onkeydown={e => { if (e.key === 'Escape') help = null }} />

<div class="views" role="group" aria-label="Time series display">
  {#each ['Processed','Overlay','Compare'] as view}
    <button class="view" type="button" aria-pressed={mode === view}
      onclick={() => choose(view)}>{view}</button>
  {/each}
  <button type="button" class="help-dot" aria-label="Time series display help"
    aria-describedby="time-help" onmouseenter={e => openHelp(e.currentTarget)}
    onfocus={e => openHelp(e.currentTarget)} onclick={e => openHelp(e.currentTarget)}
    onmouseleave={() => help = null} onblur={() => help = null}>?</button>
  <div id="time-help" role="tooltip" hidden={!help}
    style:left={help?.left + 'px'} style:top={help?.top + 'px'}>
    Overlay draws the original behind the processed signal. Compare stacks them on a shared time axis.
    Both need preprocessing that changes values. Click legend entries to hide traces.
    Processed skips loading the original, which helps on long or downsampled recordings.
  </div>
</div>
<button class="btn btn-primary" onclick={run} disabled={loading}>
  {loading ? 'Loading…' : 'Plot time series'}
</button>

<style>
  .views { display:flex; align-items:center; gap:2px; padding:3px; border-radius:7px; background:var(--bg-base) }
  .view { font-size:12px; font-weight:600; padding:6px 9px; background:transparent; color:var(--text-secondary);
    cursor:pointer; border:0; border-radius:5px }
  .view:hover { color:var(--text-primary) }
  .view[aria-pressed=true] { background:var(--bg-raised); color:var(--accent-text) }
  .help-dot { width:16px; height:16px; margin:0 6px; font-size:11px }
  #time-help { position:fixed; z-index:1000; width:min(288px,calc(100vw - 16px)); padding:10px 12px;
    background:var(--bg-raised); border:1px solid var(--border-light); color:var(--text-primary);
    font-size:12px; line-height:1.5; border-radius:7px; box-shadow:0 4px 16px #0003; pointer-events:none }
</style>
