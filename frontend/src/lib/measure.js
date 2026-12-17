// Both comparison panes use x. Keep the y scales independent because
// integration and differentiation can change the physical quantity.
export function inspectionPlot(spec, split, points) {
  if (!spec) return spec
  const layout = { ...spec.layout }
  let traces = spec.traces
  if (split) {
    const y = layout.yaxis
    layout.yaxis = { ...y, domain:[0,0.44], title:'Processed' }
    layout.yaxis2 = { ...y, domain:[0.56,1], anchor:'x', title:'Original' }
    layout.xaxis = { ...layout.xaxis, showspikes:true, spikemode:'across',
      spikesnap:'cursor', spikethickness:1, spikedash:'dot' }
    layout.hovermode = 'closest'
    traces = traces.map(t => t.name?.endsWith(' (raw)') && t.line?.dash === 'dot'
      ? { ...t, yaxis:'y2', opacity:1, line:{...t.line,dash:'solid'} } : t)
  }
  if (points.length) {
    layout.shapes = [...(layout.shapes ?? []), ...points.map(p => ({
      type:'line', xref:'x', x0:p.x, x1:p.x, yref:'paper', y0:0, y1:1,
      line:{color:'#e39923',width:1.5,dash:'dot'}
    }))]
    layout.annotations = [...(layout.annotations ?? []), ...points.map((p,i) => ({
      xref:'x',x:p.x,yref:'paper',y:1,showarrow:false,
      text:i ? 'B' : 'A',bgcolor:'#fbbf24',font:{color:'#171717'},borderpad:3
    }))]
  }
  return { ...spec, traces, layout }
}

export function measureText(points, tab) {
  const fmt = n => Number(n.toPrecision(6))
  const unit = tab === 'timeseries' ? 's' : 'Hz'
  const parts = points.map((p,i) => (i ? 'B ' : 'A ') + p.name + ' ' + fmt(p.x) + ' ' + unit + ' / ' + fmt(p.y))
  if (points.length === 2) {
    const [a,b] = points
    parts.push('Distance ' + fmt(Math.abs(b.x-a.x)) + ' ' + unit)
    if (a.curve === b.curve) parts.push('Y change ' + fmt(b.y-a.y))
  }
  return parts.join('  |  ')
}
