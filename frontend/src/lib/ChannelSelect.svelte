<script>
  // The one place channels are chosen. Everything downstream — overlays, the
  // single-channel picker, pair pickers, FDD — reads this selection.
  import { UNIT_PRESETS, normalizeUnit } from './units.js'

  import { channels, ordered } from './channels.js'
  let {
    rows = $bindable([]), onapply,
    columnNames = [],
    timeCol = -1,
    selected = $bindable([]),
    units = $bindable({}),
  } = $props()

  let query = $state('')

  // Units are off by default: most sessions never need them, and 20 extra input
  // boxes in a sidebar that is already busy is a poor trade for the sessions
  // that don't. Opening this is the gesture that says "these numbers are in
  // something", and it stays open once any unit is set.
  let showUnits = $state(false)
  $effect(() => { if (Object.keys(units).length) showUnits = true })

  function setUnit(i, raw) {
    const u = normalizeUnit(raw)
    const next = { ...units }
    if (u) next[i] = u; else delete next[i]
    units = next
  }

  /** Copy one channel's unit to every selected channel — the common case. */
  function applyToSelected(i) {
    const u = normalizeUnit(units[i])
    if (!u || selected.length === 0) return
    const next = { ...units }
    for (const c of selected) next[c] = u
    units = next
  }

  let firstSelected = $derived(selected.length ? selected[0] : null)
  let canSpread = $derived(
    firstSelected !== null && !!normalizeUnit(units[firstSelected]) && selected.length > 1
  )

  let editor
  let draft = $state([])
  let group = $state('')
  let groups = $derived([...new Set(rows.map(r => r.group).filter(Boolean))])
  let available = $derived(rows.filter(r => !groups.includes(group) || r.group === group)
    .map(r => ({...r, name:r.label || columnNames[r.i]})))
  let invalid = $derived(new Set(draft.map(c => c.label.trim() || columnNames[c.i])).size < draft.length || draft.some(c => /[<>]/.test(c.label)))
  function move(index, delta) {
    const [row] = draft.splice(index, 1)
    draft.splice(index + delta, 0, row)
  }
  function apply() {
    rows = channels(columnNames, timeCol, draft)
    selected = ordered(rows, selected)
    group = ''
    editor.close()
    onapply()
  }
  // Search only earns its space once scanning the list stops being instant.
  let searchable = $derived(available.length > 8)
  let shown = $derived(
    query.trim()
      ? available.filter(c => c.name.toLowerCase().includes(query.trim().toLowerCase()))
      : available
  )

  function toggle(i) {
    selected = selected.includes(i)
      ? selected.filter(s => s !== i)
      : ordered(rows, [...selected, i])
  }
  // "All" respects an active filter, so it reads as "all of what I'm looking at".
  function selectAll() {
    const merged = new Set([...selected, ...shown.map(c => c.i)])
    selected = ordered(rows, merged)
  }
  function selectNone() {
    const drop = new Set(shown.map(c => c.i))
    selected = selected.filter(i => !drop.has(i))
  }
</script>

<div class="chan-select">
  <div class="chan-head">
    <span class="chan-title">Channels</span>
    <span class="chan-count">{selected.length}/{available.length}</span>
  </div>

  {#if searchable}
    <input class="chan-search" type="text" placeholder="Filter channels…" bind:value={query} />
  {/if}

  <div class="chan-actions">
    <button class="btn-ghost chan-action" onclick={selectAll}>All</button>
    <button class="btn-ghost chan-action" onclick={selectNone}>None</button>
    <button class="btn-ghost chan-action" onclick={() => { draft = $state.snapshot(rows); editor.showModal() }}>Manage</button>
    <button class="btn-ghost chan-action units-toggle" class:on={showUnits}
            onclick={() => showUnits = !showUnits}
            title="Declare the physical unit of each channel">
      Units
    </button>
  </div>

  {#if groups.length}
    <select aria-label="Filter by group" bind:value={group}>
      <option value="">All groups</option>
      {#each groups as g}<option value={g}>{g}</option>{/each}
    </select>
  {/if}
  <dialog class="record-editor" bind:this={editor}>
    <h3>Manage channels</h3>
    <p>Display names and colours stay with this recording. Source columns are unchanged.</p>
    {#each draft as row, index (row.i)}
      <div class="channel-row">
        <span title={columnNames[row.i]}>{columnNames[row.i]}</span>
        <input aria-label="Display name" maxlength="64" placeholder="Display name" bind:value={row.label} />
        <input aria-label="Group" maxlength="40" placeholder="Group" bind:value={row.group} />
        <input aria-label="Colour" type="color" value={row.color || '#4488cc'} oninput={e => row.color = e.currentTarget.value} />
        <button class="btn-ghost" disabled={!row.color} onclick={() => row.color = ''}>Auto</button>
        <button class="btn-ghost" aria-label="Move up" disabled={!index} onclick={() => move(index,-1)}>&uarr;</button>
        <button class="btn-ghost" aria-label="Move down" disabled={index === draft.length-1} onclick={() => move(index,1)}>&darr;</button>
      </div>
    {/each}
    {#if invalid}<p>Choose distinct names without angle brackets.</p>{/if}
    <footer>
      <button class="btn-ghost" onclick={() => draft = channels(columnNames,timeCol,[])}>Reset</button>
      <button class="btn-ghost" onclick={() => editor.close()}>Cancel</button>
      <button class="btn" disabled={invalid} onclick={apply}>Apply channels</button>
    </footer>
  </dialog>
  <datalist id="unit-presets">
    {#each UNIT_PRESETS as u}<option value={u}></option>{/each}
  </datalist>

  <div class="chan-list">
    {#each shown as c (c.i)}
      <label class="chan-item" class:on={selected.includes(c.i)}>
        <input type="checkbox" checked={selected.includes(c.i)} onchange={() => toggle(c.i)} />
        {#if c.color}<span style:background={c.color} class="swatch"></span>{/if}
        <span class="chan-name" title={c.name}>{c.name}</span>
        {#if showUnits}
          <input
            class="chan-unit" type="text" list="unit-presets" placeholder="unit"
            value={units[c.i] ?? ''}
            onchange={(e) => setUnit(c.i, e.currentTarget.value)}
            onclick={(e) => e.preventDefault()}
            title={`Unit for ${c.name}`} />
        {/if}
      </label>
    {:else}
      <div class="chan-empty">No channel matches “{query}”.</div>
    {/each}
  </div>

  {#if showUnits}
    <div class="unit-note">
      {#if canSpread}
        <button class="btn-ghost chan-action"
                onclick={() => applyToSelected(firstSelected)}>
          Apply “{units[firstSelected]}” to all {selected.length} selected
        </button>
      {:else}
        Units label the axes; nothing is converted or rescaled.
      {/if}
    </div>
  {/if}

  {#if selected.length === 0}
    <div class="chan-warn">Select at least one channel to analyse.</div>
  {/if}
</div>

<style>
  .chan-select { padding: 0 12px; }
  .chan-head {
    display: flex; align-items: baseline; justify-content: space-between;
    margin-bottom: 6px;
  }
  .chan-title {
    font-size: 12px; text-transform: uppercase; letter-spacing: .08em;
    color: var(--text-muted);
  }
  .chan-count { font-size: 11px; color: var(--text-muted); }
  .chan-search { width: 100%; font-size: 12px; margin-bottom: 6px; }
  .chan-actions { display: flex; gap: 6px; margin-bottom: 6px; }
  .chan-action { font-size: 11px; padding: 2px 5px; }
  .chan-list {
    max-height: 190px; overflow-y: auto;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
  }
  .chan-item {
    display: flex; align-items: center; gap: 8px;
    padding: 4px 8px; cursor: pointer; font-size: 12px;
    color: var(--text-secondary);
  }
  .chan-item:hover { background: var(--bg-hover); }
  .chan-item.on { color: var(--text-primary); }
  .chan-item input[type="checkbox"] { margin: 0; flex-shrink: 0; }
  .chan-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
  .units-toggle.on { color: var(--accent); }
  /* Recessive until touched: the unit is a rarely-changed annotation, not a
     control to be drawn to. */
  .chan-unit {
    width: 62px; flex-shrink: 0; margin-left: auto;
    font-size: 11px; padding: 1px 4px;
    background: transparent; border: 1px solid transparent;
    color: var(--text-secondary); border-radius: var(--radius-sm);
  }
  .chan-unit::placeholder { color: var(--text-muted); opacity: .6; }
  .chan-unit:hover, .chan-unit:focus {
    border-color: var(--border); background: var(--bg-input, var(--bg-hover));
    color: var(--text-primary);
  }
  .unit-note { font-size: 11px; color: var(--text-muted); padding: 6px 2px; }
  .chan-empty, .chan-warn {
    font-size: 11px; color: var(--text-muted); padding: 6px 2px;
  }
  .chan-warn { color: var(--warning); }
  .channel-row { display:grid; grid-template-columns: minmax(70px,1fr) 1.5fr 1fr 32px auto auto auto; gap:6px; align-items:center; margin:6px 0 }
  .channel-row span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
  .channel-row input, select { width:100%; min-width:0 }
  .swatch { width:9px; height:9px; border-radius:50% }
</style>
