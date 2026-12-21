<script>
  import { FAMILIES } from './filterTarget.js'

  // The inputs of an attenuation target. `values` holds them under the
  // names given in `keys`, so the sidebar and the Filter tab can share this.
  let { values, keys, band = false, zeroPhase = true, idPrefix, onchange = null, row = false } = $props()
  let helpOpen = $state(false)
  const changed = () => queueMicrotask(() => onchange?.())
</script>

{#snippet number(key, label, step)}
  <div class="tf">
    <label for={idPrefix + key}>{label}</label>
    <input id={idPrefix + key} type="number" min="0" {step} bind:value={values[keys[key]]} onchange={changed} />
  </div>
{/snippet}

<div class="target-grid" class:row>
  <div class="tf">
    <label for={idPrefix + 'family'}>Family</label>
    <select id={idPrefix + 'family'} bind:value={values[keys.family]} onchange={changed}>
      {#each FAMILIES as [id, name]}<option value={id}>{name}</option>{/each}
    </select>
  </div>
  {#if band}
    {@render number('passEdge', 'Pass low (Hz)', 1)}
    {@render number('passEdge2', 'Pass high (Hz)', 1)}
    {@render number('stopEdge', 'Stop low (Hz)', 1)}
    {@render number('stopEdge2', 'Stop high (Hz)', 1)}
  {:else}
    {@render number('passEdge', 'Passband (Hz)', 1)}
    {@render number('stopEdge', 'Stopband (Hz)', 1)}
  {/if}
  {@render number('loss', 'Max loss (dB)', 0.5)}
  {@render number('atten', 'Min atten. (dB)', 5)}
</div>
<div class="target-note">
  {zeroPhase ? 'Total, after forward and backward filtering.' : 'Single forward pass.'}
  <button type="button" class="help-dot" aria-label="Help for attenuation targets"
    aria-expanded={helpOpen} onclick={() => helpOpen = !helpOpen}>?</button>
</div>
{#if helpOpen}
  <p class="target-note">
    The filter may lose at most “Max loss” at the passband edge and must reach at least
    “Min atten.” from the stopband edge on. The lowest order that does both is chosen.
    The dB values describe what happens to your data{zeroPhase
      ? ': with zero-phase on, each of the two passes is designed for half of them' : ''}.
    This changes the signal. Cutoff and order mode instead states the −3 dB point of one pass.
    Butterworth and Chebyshev II are flat in the passband; Chebyshev I and Elliptic ripple
    by up to the allowed loss and need a lower order.
  </p>
{/if}

<style>
  .target-grid { display: grid; grid-template-columns: minmax(0, 1fr) 104px; gap: 4px 6px; align-items: center; }
  .tf { display: contents; }
  .row { display: flex; flex-wrap: wrap; align-items: flex-end; }
  .row .tf { display: flex; flex-direction: column; width: 96px; }
  .row .tf:first-child { width: 120px; }
  .target-grid label { margin: 0; font-size: 11px; color: var(--text-secondary); }
  .target-grid input, .target-grid select { width: 100%; min-width: 0; font-size: 12px; padding: 3px 5px; }
  .target-note { font-size: 10.5px; color: var(--text-muted); line-height: 1.4; margin-top: 4px; }
</style>
