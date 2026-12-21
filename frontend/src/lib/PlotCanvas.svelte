<script>
  import { onDestroy } from 'svelte'
  import { plotGestures, yAxisKeys, visibleY } from './plotNavigation.js'
  import Plotly from './plotly.js'
  import Surface3D from './Surface3D.svelte'

  // One Plotly div. Takes a finished spec from plotSpec.js so the same chart
  // definition can be mounted in the main area, a grid cell, or an Overview row.
  // uirev: Plotly's uirevision. While it stays the same, a redraw with new
  // data keeps the zoom and pan the user set; a new value starts afresh.
  let { spec = null, height = null, onRelayout = null, onSelected = null,
        onClick = null, linkedCursor = false, uirev = null } = $props()

  let el = $state(null)
  // The two comparison panes have one time axis. A single guide spans
  // both even when their sample grids differ after resampling.
  $effect(() => {
    const node = el
    if (!linkedCursor || !node) return
    const hide = () => node.style.removeProperty('--guide-x')
    const move = event => {
      const area = node._fullLayout?._size
      if (!area || event.buttons) return hide()
      const box = node.getBoundingClientRect()
      const x = event.clientX - box.left
      const y = event.clientY - box.top
      if (x < area.l || x > area.l + area.w || y < area.t || y > area.t + area.h) return hide()
      node.style.setProperty('--guide-x', x + 'px')
      node.style.setProperty('--guide-top', area.t + 'px')
      node.style.setProperty('--guide-height', area.h + 'px')
    }
    node.addEventListener('pointermove',move)
    node.addEventListener('pointerleave',hide)
    return () => {
      hide()
      node.removeEventListener('pointermove',move)
      node.removeEventListener('pointerleave',hide)
    }
  })
  let focused = $state(false)
  let frame
  let container
  $effect(() => {
    if (!focused || !container) return
    const siblings = []
    for (let current = container; current?.parentElement && current !== document.body; current = current.parentElement) {
      for (const other of current.parentElement.children) {
        if (other !== current && other instanceof HTMLElement && !other.inert) {
          siblings.push(other)
          other.inert = true
        }
      }
    }
    container.querySelector('.expand')?.focus({preventScroll:true})
    return () => { for (const other of siblings) other.inert = false }
  })
  let autoY = $state(false)
  let lines = $derived(spec?.traces?.some(t => t.type === 'scatter' || !t.type) &&
    !spec?.traces?.some(t => t.z || t.type === 'bar') && (!spec.layout.xaxis?.type || spec.layout.xaxis.type === 'linear'))
  function scaleY() {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      if (!autoY || !lines || !el?._fullLayout) return
      const {xaxis} = el._fullLayout
      if (!xaxis || xaxis.type !== 'linear') return
      const update = {}
      for (const key of yAxisKeys(el._fullLayout)) {
        const axis = el._fullLayout[key]
        if ( !['linear','log'].includes(axis.type)) continue
        const range = visibleY(el.data, key.replace('axis',''), [...xaxis.range].sort((a,b)=>a-b),axis.type === 'log')
        if (range) update[key+'.range'] = axis.range[0] > axis.range[1] ? range.reverse() : range
      }
      if (Object.keys(update).length) Plotly.relayout(el,update)
    })
  }
  $effect(() => {
    const node = el
    if (node) return plotGestures(node, change => Plotly.relayout(node,change), () => autoY = false)
  })
  function toggleScale() {
    autoY = !autoY
    if (autoY) scaleY()
    else Plotly.relayout(el, Object.fromEntries(yAxisKeys(el._fullLayout).map(k => [k + '.autorange', true])))
  }

  let observer = null
  let boundEl = null
  const renders = new Set()

  // A 3D surface is not drawn by Plotly (see Surface3D.svelte).
  let surface = $derived(spec?.traces?.length === 1 && spec.traces[0].type === 'surface')

  /**
   * Carry legend-hidden traces over a redraw of the same chart. Zooming
   * re-fetches the window and hands over fresh traces, which would otherwise
   * bring back every series the user had clicked off in the legend. Only
   * applied when the redraw has exactly the same trace names, so a different
   * chart or channel set starts with everything shown.
   */
  function keepLegendHidden(div, traces) {
    const old = div?.data
    if (!old?.length) return traces
    const hidden = new Set(old.filter(t => t.visible === 'legendonly').map(t => t.name))
    if (!hidden.size) return traces
    const names = traces.map(t => t.name)
    if (names.length !== old.length || names.some((n, i) => n !== old[i].name)) return traces
    return traces.map(t => (hidden.has(t.name) && t.visible === undefined
      ? { ...t, visible: 'legendonly' } : t))
  }

  // react() initialises the div on first call, so this doubles as setup — there
  // is deliberately no onMount plot creation to race it.
  $effect(() => {
    const _ = spec
    if (!el || surface) return
    const layout = spec?.layout ?? {}
    const render = Plotly.react(el, keepLegendHidden(el, spec?.traces ?? []),
                 uirev != null && spec ? { ...layout, uirevision: uirev } : layout,
                 { responsive: true, doubleClick:'reset+autosize', displaylogo:false })
    renders.add(render)
    render.then(() => { renders.delete(render); if (autoY) scaleY() }, error => {
      renders.delete(render)
      console.error('Plot rendering failed', error)
    })
    // Plotly only exposes .on() once the div is initialised, which react() has
    // just done. Bound once, but as dispatchers that read the *current* handler
    // when the event fires. Binding the handlers themselves froze whichever
    // were set on the first draw: the main chart is reused across tabs, so
    // after opening FFT (zoom only) the FDD tab never got its click, and
    // picking a frequency on the singular-value curves did nothing. Bound per
    // div: switching to a 3D surface and back makes a new one.
    if (boundEl !== el && typeof el.on === 'function') {
      el.on('plotly_relayout', (e) => {
        if (autoY && Object.keys(e).some(key=>key.startsWith('xaxis.'))) scaleY()
        onRelayout?.(e)
      })
      el.on('plotly_restyle', () => { if (autoY) scaleY() })
      el.on('plotly_click', (e) => onClick?.(e))
      el.on('plotly_selected', (e) => onSelected?.(e))
      el.on('plotly_deselect', () => onSelected?.(null))
      boundEl = el
    }
  })

  // The plot lives inside flex/grid parents whose size settles after layout, and
  // Plotly's `responsive` only follows the window. Watch the box itself.
  $effect(() => {
    if (!el) return
    observer = new ResizeObserver(() => { if (el) Plotly.Plots.resize(el) })
    observer.observe(el)
    return () => { observer?.disconnect(); observer = null }
  })

  onDestroy(() => {
    // Plotly emits its final event asynchronously. Purging sooner removes
    // the emitter while a zoom or tab change is still finishing.
    cancelAnimationFrame(frame)
    const node = boundEl
    if (node) Promise.allSettled([...renders]).then(() => Plotly.purge(node))
  })
</script>

<div bind:this={container} class="figure-frame" class:focused>
  {#if spec}
    <div class="figure-tools">
      <button class="expand" aria-label={focused ? 'Exit focus' : 'Focus plot'} aria-pressed={focused}
        title={focused ? 'Exit focus (Esc)' : 'Focus plot (F)'} onclick={() => focused = !focused}>
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
          <path d={focused ? 'M1 5h4V1 M11 1v4h4 M1 11h4v4 M11 15v-4h4' : 'M1 6V1h5 M10 1h5v5 M1 10v5h5 M10 15h5v-5'}/>
        </svg>
      </button>
      {#if lines}
        <button aria-pressed={autoY} title="Scale Y to visible traces. Wheel zooms X, Shift + wheel zooms Y, right-drag pans. Alt + wheel scrolls the page." onclick={toggleScale}>Auto Y</button>
      {/if}
    </div>
  {/if}
{#if surface}
  <div class="plot-canvas" style={height ? `height:${height}` : ''}><Surface3D {spec} /></div>
{:else}
  <div bind:this={el} class="plot-canvas" class:guide={linkedCursor} style={height ? `height:${height}` : ''}></div>
{/if}
</div>

<style>
  .figure-frame { width:100%; height:100%; min-width:0; min-height:0; position:relative }
  .figure-frame.focused { position:fixed; inset:0; z-index:9999; background:var(--bg-base); padding:10px; box-sizing:border-box }
  .figure-tools { position:absolute; top:2px; left:3px; z-index:4; display:flex; gap:3px }
  .figure-tools button { display:flex; align-items:center; border:1px solid var(--border); border-radius:4px;
    background:var(--bg-panel); color:var(--text-secondary); height:22px; padding:0 5px; font-size:11px; cursor:pointer }
  .figure-tools button:hover, .figure-tools button[aria-pressed=true] { border-color:var(--accent); color:var(--accent-text) }
  .focused .figure-tools { top:12px; left:13px }

  .guide { position: relative; }
  .guide::after {
    content: '';
    position: absolute;
    top: var(--guide-top);
    height: var(--guide-height);
    left: var(--guide-x, -10000px);
    border-left: 1px dashed var(--text-secondary);
    pointer-events: none;
  }
</style>
