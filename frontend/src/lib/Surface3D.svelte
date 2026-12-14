<script>
  // A time-frequency surface in 3D: the 'surface' trace of a plotSpec.js
  // spec, drawn by scene3d.js (via View3D) instead of Plotly, whose 3D
  // traces load a pre-built bundle of ~145 packages under licenses beyond
  // MIT and BSD. Drag to rotate, shift-drag to pan, wheel to zoom,
  // double-click to reset; hovering shows the value under the mouse.
  import View3D from './View3D.svelte'
  import { surfaceScene } from './surface3d.js'
  import { stopsOf } from './colorscales.js'
  import { niceTicks, fmtTick } from './scene3d.js'

  let { spec } = $props()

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
</script>

<div class="surface3d" style="background:{layout.paper_bgcolor ?? 'transparent'}; color:{axes.text}">
  {#if layout.title?.text}<div class="title" style="color:{layout.title.font?.color ?? axes.text}">{layout.title.text}</div>{/if}
  <div class="body">
    <div class="view">
      <View3D scene={built.scene} bounds={built.bounds} view={VIEW} axes={axes} triad={false} />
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
