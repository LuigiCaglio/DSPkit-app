import Plotly from './plotly.js'
import { runtimeVersions } from './settingsExport.js'

// Build a standalone document using text nodes for every recording-derived value.
export async function reportFile(root, snapshot, measurement, note, view) {
  const charts = [...root.querySelectorAll('.js-plotly-plot')].filter(el => el.data?.length && el.clientWidth)
  if (!charts.length) throw Error('Open a 2D chart before creating a report.')
  const doc = document.implementation.createHTMLDocument('DSPkit analysis')
  const add = (tag, text, parent=doc.body) => {
    const node = doc.createElement(tag)
    node.textContent = text
    parent.append(node)
    return node
  }
  add('meta','',doc.head).setAttribute('charset','utf-8')
  add('style',`
    body{font:15px/1.5 system-ui;color:#17233b;margin:4% auto;padding:0 4%;max-width:1060px}
    h1{font-size:26px;overflow-wrap:anywhere}h2{font-size:17px;color:#3749ac}
    img{width:100%;break-inside:avoid}pre,p{white-space:pre-wrap;overflow-wrap:anywhere}
    pre{font-size:12px;padding:14px;background:#f1f4fa}h2{break-after:avoid}
    @media print{body{margin:0;padding:0}img{max-height:85vh;object-fit:contain}}
  `,doc.head)
  const {recording:r, settings:s} = snapshot
  add('h2','DSPkit / ' + s.activeTab)
  add('h1',r.filename)
  add('p',[snapshot.capturedAt, r.samples + ' samples', (r.sampleRateHz ?? 'Unknown') + ' Hz',
    r.rateSource].join('  |  '))
  add('p','Selected channels: ' + s.signalCols.map(i => r.columns[i]).join(', '))
  add('p','Preprocessing: ' + (snapshot.preprocessingSteps.join(' / ') || 'Off'))
  add('h2','Displayed results')
  add('p',view + ' Charts show the current view and may be thinned. Use CSV for numerical data.')
  for (const entry of snapshot.annotations ?? []) add('p',entry.context + ' - ' + entry.text)
  if (measurement) add('p',measurement + (note ? '\n' + note : ''))
  for (const table of root.querySelectorAll('table')) {
    if (table.offsetWidth) add('pre',table.innerText)
  }
  const versions = runtimeVersions()
  for (const chart of charts) {
    const img = add('img','')
    img.alt = chart.layout?.title?.text || s.activeTab
    img.src = await Plotly.toImage(chart,{format:'png',scale:1.5})
  }
  add('h2','Current controls')
  add('p','Settings at export time may include edits made since the last run.')
  add('pre',JSON.stringify({...snapshot,versions:await versions},null,2))
  const link = document.createElement('a')
  link.download = r.filename.replace(/\.[^.]+$/, '') + '-' + s.activeTab + '-report.html'
  link.href = URL.createObjectURL(new Blob(['<!doctype html>',doc.documentElement.outerHTML],{type:'text/html'}))
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href),30000)
}
