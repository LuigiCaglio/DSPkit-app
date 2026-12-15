<script>
  // A time-frequency surface in 3D: the 'surface' trace of a plotSpec.js
  // spec, drawn by scene3d.js (via View3D) instead of Plotly, whose 3D
  // traces load a pre-built bundle of ~145 packages under licenses beyond
  // MIT and BSD. Drag to rotate, shift-drag to pan, wheel to zoom,
  // double-click to reset; hovering shows the value under the mouse. The
  // faces are drawn with WebGL (gl3d.js), so turning the view stays smooth.
  import View3D from './View3D.svelte'
  import { surfaceScene } from './surface3d.js'
  import { stopsOf } from './colorscales.js'
  import { niceTicks, fmtTick } from './scene3d.js'

  let { spec } = $props()

  let view = $state(null)
  let viewEl = $state(null)

  // Plotly's default eye for this chart was (1.5, -1.6, 0.9): seen from the
  // front-right, a little above, with time running left to right.
  const VIEW = { yaw: -46.8, pitch: 22.3 }

  const trace = $derived(spec.traces[0])
  const layout = $derived(spec.layout ?? {})
  const titleOf = (ax) => layout.scene?.[ax]?.title?.text ?? ''
  const built = $derived(surfaceScene(trace, { zUnit: trace.db ? 'dB' : '' }))
  const axes = $derived({
    x: { range: built.ranges.x, title: titleOf('xaxis') },
    y: { range: built.ranges.y, title: titleOf('yaxis') },
    z: { range: built.ranges.z, title: titleOf('zaxis') },
    grid: layout.scene?.xaxis?.gridcolor ?? 'rgba(128, 128, 128, 0.3)',
    text: layout.font?.color ?? '#94a3b8',
  })
  const bar = $derived.by(() => {
    const { cmin, cmax } = built
    const ticks = niceTicks(cmin, cmax, 4).map(v => ({ v, at: (v - cmin) / ((cmax - cmin) || 1) }))
    const stops = stopsOf(trace.colorscale)
    return { ticks, gradient: `linear-gradient(to top, ${stops.join(', ')})`,
             title: trace.colorbar?.title?.text ?? trace.unit ?? '' }
  })

  /**
   * Save the view as drawn, with its title and colour bar, as a PNG: what
   * Plotly's "download plot as png" gave for this chart.
   */
  function exportPng() {
    const snap = view.snapshot()
    const k = snap.width / viewEl.clientWidth          // device pixels per CSS pixel
    const title = layout.title?.text ?? ''
    const top = title ? Math.round(28 * k) : 0, barW = Math.round(90 * k)
    const out = document.createElement('canvas')
    out.width = snap.width + barW
    out.height = snap.height + top
    const ctx = out.getContext('2d')
    ctx.fillStyle = layout.paper_bgcolor ?? '#ffffff'
    ctx.fillRect(0, 0, out.width, out.height)
    ctx.fillStyle = axes.text
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    if (title) {
      ctx.font = `${Math.round(14 * k)}px sans-serif`
      ctx.fillText(title, out.width / 2, top / 2)
    }
    ctx.drawImage(snap, 0, top)
    // colour bar: the ramp bottom to top, ticks to its right, unit beside them
    const x0 = snap.width + 6 * k, y0 = top + 24 * k, h = snap.height - 48 * k, w = 14 * k
    const stops = stopsOf(trace.colorscale)
    const g = ctx.createLinearGradient(0, y0 + h, 0, y0)
    stops.forEach((c, i) => g.addColorStop(i / (stops.length - 1), c))
    ctx.fillStyle = g
    ctx.fillRect(x0, y0, w, h)
    ctx.fillStyle = axes.text
    ctx.textAlign = 'left'
    ctx.font = `${Math.round(10 * k)}px monospace`
    for (const t of bar.ticks) ctx.fillText(fmtTick(t.v), x0 + w + 4 * k, y0 + h * (1 - t.at))
    ctx.save()
    ctx.translate(out.width - 12 * k, y0 + h / 2)
    ctx.rotate(Math.PI / 2)
    ctx.textAlign = 'center'
    ctx.font = `${Math.round(11 * k)}px sans-serif`
    ctx.fillText(bar.title, 0, 0)
    ctx.restore()
    const a = document.createElement('a')
    a.href = out.toDataURL('image/png')
    a.download = `${(title || 'surface').replace(/[^\w.-]+/g, '_')}_3d.png`
    a.click()
  }
</script>

<div class="surface3d" style="background:{layout.paper_bgcolor ?? 'transparent'}; color:{axes.text}">
  {#if layout.title?.text}<div class="title" style="color:{layout.title.font?.color ?? axes.text}">{layout.title.text}</div>{/if}
  <div class="body">
    <div class="view" bind:this={viewEl}>
      <View3D bind:this={view} scene={built.scene} bounds={built.bounds} view={VIEW} axes={axes} triad={false} />
      <button class="png" title="Save this view as a PNG" onclick={exportPng}>⬇ PNG</button>
    </div>
    <div class="colorbar" title={bar.title}>
      <div class="ramp" style="background:{bar.gradient}">
        {#each bar.ticks as t}
          <span class="tick" style="bottom:{t.at * 100}%">{fmtTick(t.v)}</span>
        {/each}
      </div>
      <div class="unit">{bar.title}</div>
    </div>
  </div>
</div>

<style>
  .surface3d { display: flex; flex-direction: column; width: 100%; height: 100%; min-height: 0; }
  .title { text-align: center; font-size: 13px; padding-top: 4px; }
  .body { flex: 1; display: flex; min-height: 0; }
  .view { flex: 1; min-width: 0; position: relative; }
  .png {
    position: absolute; top: 6px; right: 6px; font-size: 11px; padding: 2px 8px;
    border-radius: 4px; border: 1px solid rgba(128, 128, 128, 0.4);
    background: transparent; color: inherit; cursor: pointer; opacity: 0.75;
  }
  .png:hover { opacity: 1; }
  .colorbar { width: 74px; display: flex; align-items: stretch; padding: 24px 0 24px 4px; }
  .ramp { position: relative; width: 14px; }
  .tick {
    position: absolute; left: 18px; transform: translateY(50%);
    font: 10px var(--font-mono, monospace); white-space: nowrap;
  }
  .unit {
    writing-mode: vertical-rl; font-size: 11px; margin-left: 36px; text-align: center;
    white-space: nowrap;
  }
</style>
