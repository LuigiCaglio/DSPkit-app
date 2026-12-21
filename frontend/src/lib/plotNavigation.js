// Plotly stores log-axis ranges in decades. Pixel fractions run bottom-up for Y.
export function zoomRange([a,b], fraction, factor) {
  const centre = a + (b-a)*fraction
  return [centre + (a-centre)*factor, centre + (b-centre)*factor]
}

export function visibleY(traces, axis, [left,right], log) {
  let lo = Infinity, hi = -Infinity
  for (const trace of traces) {
    if ((trace.yaxis || 'y') !== axis || trace.visible === false ||
        trace.visible === 'legendonly' || !trace.x || !trace.y) continue
    for (let i=0; i<trace.x.length; i++) {
      const x = trace.x[i], y = trace.y[i]
      if (!Number.isFinite(x) || x < left || x > right || !Number.isFinite(y) || (log && y <= 0)) continue
      lo = Math.min(lo,y)
      hi = Math.max(hi,y)
    }
  }
  if (lo === Infinity) return null
  if (log) { lo = Math.log10(lo); hi = Math.log10(hi) }
  const pad = (hi-lo)*0.07 || (log ? 0.1 : Math.abs(lo)*0.05 || 1)
  return [lo-pad, hi+pad]
}

// 'yaxis', 'yaxis2', ... as present on a layout.
export const yAxisKeys = layout => Object.keys(layout).filter(k => /^yaxis\d*$/.test(k))

export function plotGestures(node, relayout, manualY) {
  const controller = new AbortController()
  const listen = (name, fn) => node.addEventListener(name,fn,{capture:true, passive:false, signal:controller.signal})
  function axes(event) {
    if (!event.target.closest('.nsewdrag')) return
    const layout = node._fullLayout
    const rect = node.getBoundingClientRect()
    const x = layout.xaxis
    const py = event.clientY - rect.top
    const key = yAxisKeys(layout).find(k => py >= layout[k]._offset && py <= layout[k]._offset+layout[k]._length)
    const y = key && layout[key]
    if (!x || !y) return
    return { x,y, key,
      fx:(event.clientX-rect.left-x._offset)/x._length, fy:1-(py-y._offset)/y._length }
  }
  listen('wheel', e => {
    if (e.altKey || e.ctrlKey || e.metaKey || !e.deltaY) return
    const a = axes(e)
    if (!a) return
    const axis = e.shiftKey ? a.y : a.x
    if (axis.fixedrange || !['linear','log'].includes(axis.type)) return
    e.preventDefault()
    e.stopPropagation()
    if (e.shiftKey) manualY()
    const factor = Math.exp(Math.max(-0.45,Math.min(0.45,e.deltaY*(e.deltaMode ? 0.06 : 0.002))))
    const range = zoomRange(axis.range,e.shiftKey ? a.fy : a.fx,factor)
    if (range[0] !== range[1]) relayout({[(e.shiftKey ? a.key : 'xaxis')+'.range']:range})
  })
  let drag, frame
  listen('contextmenu', e => { if (drag || axes(e)) e.preventDefault() })
  listen('mousedown', e => { if (e.button === 2 && drag) e.stopImmediatePropagation() })
  listen('pointerdown', e => {
    if (e.button !== 2) return
    const a = axes(e)
    if (!a) return
    e.preventDefault()
    e.stopPropagation()
    node.setPointerCapture(e.pointerId)
    drag = {...a, x0:e.clientX, y0:e.clientY, xr:[...a.x.range], yr:[...a.y.range]}
  })
  listen('pointermove', e => {
    if (!drag) return
    const {x,y,key,x0,y0,xr,yr} = drag
    const update = {}
    if (!x.fixedrange) update['xaxis.range'] = xr.map(v=>v-(e.clientX-x0)*(xr[1]-xr[0])/x._length)
    if (!y.fixedrange && Math.abs(e.clientY-y0)>3) {
      manualY()
      update[key+'.range'] = yr.map(v=>v+(e.clientY-y0)*(yr[1]-yr[0])/y._length)
    }
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(()=>relayout(update))
  })
  const stop = () => { drag = null }
  listen('lostpointercapture',stop)
  listen('pointercancel',stop)
  return () => { controller.abort(); cancelAnimationFrame(frame) }
}
