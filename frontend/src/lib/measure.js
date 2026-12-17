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
  const parts = points.map((p,i) => {
    const prefix = (i ? 'B ' : 'A ') + p.name + ' ' + fmt(p.x) + ' ' + unit
    if (unit === 's') return prefix + ' / ' + fmt(p.y)
    const period = p.x > 0 ? fmt(1 / p.x) + ' s' : 'DC'
    return prefix + (p.peak ? ' peak' : '') + ' / ' + period + ' / ' +
      (p.quantity || (tab === 'psd' ? 'PSD' : 'Amplitude')) + ' ' + fmt(p.y)
  })
  if (points.length === 2) {
    const [a,b] = points
    parts.push('Distance ' + fmt(Math.abs(b.x-a.x)) + ' ' + unit)
    if (a.curve === b.curve) parts.push('Y change ' + fmt(b.y-a.y))
  }
  return parts.join('  |  ')
}

// A thinned trace can omit neighbouring bins. Never infer a local maximum on it.
export function spectralPoint(point, snap, complete) {
  const { data, pointNumber:k } = point
  const x = data.x, y = data.y
  let best = k
  let distance = Infinity
  if (complete && snap && point.x > 0) {
    for (let i = Math.max(1,k-5); i <= Math.min(y.length-2,k+5); ++i) {
      if (![y[i-1], y[i], y[i+1]].every(Number.isFinite)) continue
      if (y[i] <= y[i-1] || y[i] <= y[i+1]) continue
      const d = Math.abs(x[i]-point.x)
      if (d < distance || (d === distance && y[i] > y[best])) {
        best = i
        distance = d
      }
    }
  }
  return Number.isFinite(distance) ? { x:x[best], y:y[best], peak:true }
    : { x:point.x, y:point.y, peak:false }
}

export function harmonicGuides(layout, fundamental, bounds) {
  if (!(fundamental > 0) || !bounds) return
  for (let n = 2; n <= 6; n++) {
    const x = n * fundamental
    if (x < bounds[0] || x > bounds[1]) continue
    layout.shapes.push({ type:'line', xref:'x', x0:x, x1:x, yref:'paper', y0:0, y1:1,
      line:{color:'#22b8ad',width:1,dash:'dash'} })
    layout.annotations.push({ xref:'x', x, yref:'paper', y:0.91, showarrow:false,
      text:n + 'x', font:{color:'#22b8ad',size:11}, hovertext:Number(x.toPrecision(7)) + ' Hz' })
  }
}
