<script>
  import { onMount } from 'svelte'
  import Plotly from './plotly.js'
  import { plotTheme } from './theme.svelte.js'
  import { achievedText, designText, responsePlot } from './filterTarget.js'

  // The total magnitude response of a designed filter, against its requirement.
  let { design, onclose } = $props()
  let dialog
  let plot = $state(null)
  let floor = $state('')

  const view = $derived(responsePlot(design, floor, plotTheme()))

  // Plotly edits the range arrays it is given when the user drag-zooms, so it
  // only ever gets copies of the ranges "Reset view" returns to.
  const reset = () => Plotly.relayout(plot, { 'xaxis.range': [...view.x], 'yaxis.range': [...view.y] })

  $effect(() => {
    if (!plot) return
    const t = plotTheme()
    Plotly.react(plot, [{
      x: design.freqs, y: design.response_db, type: 'scatter', mode: 'lines',
      name: 'total response', line: { color: t.series[0], width: 1.8 },
      hovertemplate: '%{x:.4g} Hz: %{y:.2f} dB<extra></extra>',
    }], {
      paper_bgcolor: t.paper, plot_bgcolor: t.bg, font: { color: t.text, size: 11 },
      margin: { l: 60, r: 14, t: 10, b: 42 }, showlegend: false,
      xaxis: { title: { text: 'Frequency [Hz]' }, gridcolor: t.grid, range: [...view.x], zeroline: false },
      yaxis: { title: { text: 'Gain [dB]' }, gridcolor: t.grid, range: [...view.y], zeroline: false },
      shapes: view.shapes.map(s => ({ ...s })),
    }, { displayModeBar: false, scrollZoom: true, doubleClick: false, responsive: true })
  })

  onMount(() => {
    dialog.showModal()
    const node = plot
    node.on?.('plotly_doubleclick', reset)
    // The first draw happens before the dialog has its final size.
    requestAnimationFrame(() => {
      Plotly.Plots.resize(node)
      node.removeAllListeners?.('plotly_doubleclick')
      node.on('plotly_doubleclick', reset)
    })
    return () => Plotly.purge(node)
  })
</script>

<dialog class="record-editor response-dialog" bind:this={dialog} onclose={onclose}
  aria-label="Filter response">
  <h3>Filter response</h3>
  <p>{designText(design)}</p>
  <p>Achieved: {achievedText(design)}.</p>
  {#if design.warning}<p class="warn">{design.warning}</p>{/if}
  <div class="response-note" role="status">{view.note}</div>
  <div class="response-plot" bind:this={plot}></div>
  <p class="hint">Shaded areas are what the requirement rules out. Drag or scroll to zoom; double-click to reset.</p>
  <footer>
    <label for="response-floor">Display floor (dB)</label>
    <input id="response-floor" type="number" step="10" placeholder="Auto" bind:value={floor}
      title="Lower limit of this plot only. The filtered data are not affected." />
    <button type="button" class="btn-ghost" onclick={reset}>Reset view</button>
    <button type="button" class="btn-ghost" onclick={() => dialog.close()}>Close</button>
  </footer>
</dialog>

<style>
  .response-dialog { width: min(760px, 94vw); max-height: 92vh; margin: auto; }
  .response-plot { width: 100%; height: min(380px, 52vh); }
  p { margin-bottom: 4px; }
  .warn { color: var(--warning); }
  .hint, .response-note { font-size: 11px; color: var(--text-muted); }
  .response-note { min-height: 16px; }
  footer { align-items: center; flex-wrap: wrap; }
  footer label { font-size: 12px; color: var(--text-secondary); }
  footer input { width: 90px; margin-right: auto; }
</style>
