<script>
  import { tick } from 'svelte'
  import { isExtra, pinKey, readPins, visibleCategories } from './navigation.js'

  let { categories, active, select } = $props()
  let open = $state(false)
  let trigger = $state(null)
  let dropdown = $state(null)
  let bar = $state(null)
  let storageWarning = $state(false)
  let pins = $state([])
  let extras = $derived(categories.filter(isExtra))
  let visible = $derived(visibleCategories(categories, pins, active))

  const descriptions = {
    timeFreq: ['Time-frequency', 'Track changing frequencies with STFT, wavelets and the Explorer.'],
    decomposition: ['Decomposition', 'Separate signal components and inspect envelopes.'],
    multiChannel: ['Multi-channel', 'Compare sensors, coherence and FDD mode shapes.'],
    structural: ['Structural', 'Estimate damping and calculate response spectra.'],
    statistics: ['Statistics', 'Explore distributions and windowed statistics.'],
  }

  $effect(() => {
    try { pins = readPins(localStorage.getItem(pinKey), categories) }
    catch { storageWarning = true }
  })

  function togglePin(id) {
    pins = pins.includes(id) ? pins.filter(p => p !== id) : [...pins, id]
    try {
      localStorage.setItem(pinKey, JSON.stringify(pins))
      storageWarning = false
    } catch { storageWarning = true }
  }

  function dismiss(event) {
    if (open && !dropdown?.contains(event.target) && !trigger?.contains(event.target)) open = false
  }

  async function choose(id) {
    open = false
    if (id !== active) select(id)
    await tick()
    bar.querySelector('[aria-current="page"]')?.focus()
  }

  function keydown(event) {
    if (open && event.key === 'Escape') {
      open = false
      trigger.focus()
    }
  }

  function syncPins(event) {
    if (event.key === pinKey || event.key === null) pins = readPins(event.newValue, categories)
  }
</script>

<svelte:window onpointerdown={dismiss} onfocusin={dismiss} onkeydown={keydown} onstorage={syncPins} />

<nav class="category-bar" aria-label="Analysis categories" bind:this={bar}>
  {#each visible as cat (cat.id)}
    <button class="cat-btn" class:active={active === cat.id}
      aria-current={active === cat.id ? 'page' : undefined}
      onclick={() => { open = false; select(cat.id) }}>{descriptions[cat.id]?.[0] ?? cat.label}</button>
  {/each}
  <button class="cat-btn more" bind:this={trigger} aria-expanded={open}
    aria-controls="more-analyses" onclick={() => open = !open}>
    More analyses
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M2 4l4 4 4-4" stroke="currentColor" fill="none" stroke-width="1.5"/>
    </svg>
  </button>

  <div id="more-analyses" bind:this={dropdown} hidden={!open}>
    <div class="hint">Use the pushpin to keep a category in the bar.</div>
    {#each extras as cat (cat.id)}
      {@const title = descriptions[cat.id]?.[0] ?? cat.label}
      {@const pinned = pins.includes(cat.id)}
      <div class="entry" class:current={cat.id === active}>
        <button class="choice" onclick={() => choose(cat.id)}>
          <strong>{title}</strong>
          <span>{descriptions[cat.id]?.[1] ?? cat.tabs.map(t => t.label).join(', ')}</span>
        </button>
        <button class="pin" aria-label={'Pin ' + title} aria-pressed={pinned}
          title={(pinned ? 'Unpin ' : 'Pin ') + title} onclick={() => togglePin(cat.id)}>
          <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
            <g transform={pinned ? undefined : 'rotate(35 12 12)'} stroke="currentColor"
              stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">
              <path d="M7 3H17V5L15.5 6V11L19 14V15H5V14L8.5 11V6L7 5Z"
                fill={pinned ? 'currentColor' : 'none'} />
              <path d="M12 15V22" />
            </g>
          </svg>
        </button>
      </div>
    {/each}
    {#if storageWarning}<div class="hint" role="status">Browser storage unavailable. Pins last until reload.</div>{/if}
  </div>
</nav>

<style>
  .category-bar { position:relative; overflow:visible; flex-wrap:wrap; z-index:12; }
  .more { margin-left:auto; display:flex; align-items:center; gap:7px; color:var(--text-secondary); }
  .more[aria-expanded=true] { color:var(--accent-text); background:var(--bg-raised); }
  .more[aria-expanded=true] svg { transform:rotate(180deg); }
  #more-analyses {
    position:absolute; top:calc(100% + 4px); right:6px; width:min(340px,calc(100% - 12px));
    max-height:calc(100dvh - 200px); overflow-y:auto; overscroll-behavior:contain;
    background:var(--bg-surface); border:1px solid var(--border-light); border-radius:10px;
    box-shadow:0 12px 32px #0004; padding:6px;
  }
  .hint { padding:7px 9px 10px; font-size:11px; color:var(--text-secondary); }
  .entry { display:flex; align-items:center; border-radius:7px; }
  .entry.current { background:var(--bg-raised); }
  .entry button { background:none; border:0; cursor:pointer; border-radius:6px; }
  .choice { text-align:left; flex:1; padding:10px; color:var(--text-primary); }
  .choice strong { display:block; font-size:13px; font-weight:600; }
  .choice span { display:block; font-size:12px; color:var(--text-secondary); margin-top:3px; line-height:1.35; }
  .pin { padding:10px; color:var(--text-secondary); display:flex; }
  .entry button:hover { background:var(--bg-hover); }
  .pin[aria-pressed=true], .pin:hover, .current strong { color:var(--accent-text); }
  button:focus-visible { outline:2px solid var(--accent); outline-offset:-2px; }
  @media (max-width:1000px) { .cat-btn { padding:9px 8px; } }
</style>
