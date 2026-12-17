<script>
  import { onDestroy } from 'svelte'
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
                 { responsive: true })
    renders.add(render)
    render.then(() => renders.delete(render), error => {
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
      el.on('plotly_relayout', (e) => onRelayout?.(e))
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
    const node = boundEl
    if (node) Promise.allSettled([...renders]).then(() => Plotly.purge(node))
  })
</script>

{#if surface}
  <div class="plot-canvas" style={height ? `height:${height}` : ''}><Surface3D {spec} /></div>
{:else}
  <div bind:this={el} class="plot-canvas" class:guide={linkedCursor} style={height ? `height:${height}` : ''}></div>
{/if}

<style>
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
