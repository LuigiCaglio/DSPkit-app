<script>
  import { achievedText, requestDesign, specComplete } from './filterTarget.js'
  import FilterResponseDialog from './FilterResponseDialog.svelte'

  // Order, achieved attenuation and the response of the target being typed,
  // before and after it is applied.
  let { spec, fs } = $props()
  let result = $state(null)
  let showing = $state(false)

  // A string, so the request is repeated only when a value actually changes.
  const request = $derived(fs && specComplete(spec) ? JSON.stringify([spec, fs]) : '')

  $effect(() => {
    if (!request) { result = null; showing = false; return }
    const [s, rate] = JSON.parse(request)
    const controller = new AbortController()
    const timer = setTimeout(() => {
      requestDesign(s, rate, controller.signal).then(r => { result = r }).catch(() => {})
    }, 200)
    return () => { clearTimeout(timer); controller.abort() }
  })
</script>

<div class="readout" aria-live="polite">
  {#if !request}
    <span>{fs ? 'Fill in both edges to design the filter.' : 'Set a sample rate first.'}</span>
  {:else if result?.error}
    <span class="bad">{result.error}</span>
  {:else if result?.design}
    <span>Order {result.design.order}. {achievedText(result.design)}.</span>
    {#if result.design.warning}<span class="warn">{result.design.warning}</span>{/if}
    <button type="button" class="btn-ghost" onclick={() => showing = true}>Show response</button>
  {/if}
</div>
{#if showing && result?.design}
  <FilterResponseDialog design={result.design} onclose={() => showing = false} />
{/if}

<style>
  .readout { display: flex; flex-direction: column; align-items: flex-start; gap: 4px;
    font-size: 10.5px; color: var(--text-muted); line-height: 1.4; margin-top: 4px; }
  .bad { color: var(--danger); }
  .warn { color: var(--warning); }
</style>
