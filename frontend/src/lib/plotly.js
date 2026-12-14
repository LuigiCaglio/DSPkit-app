/**
 * The Plotly build this app needs: plotly's core plus the trace types the
 * charts in plotSpec.js use. plotly.js-dist-min ships every trace type
 * (maps, finance, polar, ...) in one pre-built file, which also hides the
 * packages inside it from the third-party notices.
 *
 * A new trace type must be registered here, or Plotly rejects it at draw
 * time with "trace type not found".
 */
import Plotly from 'plotly.js/lib/core'
import scatter from 'plotly.js/lib/scatter'
import scattergl from 'plotly.js/lib/scattergl'
import bar from 'plotly.js/lib/bar'
import heatmap from 'plotly.js/lib/heatmap'
import contour from 'plotly.js/lib/contour'
import surface from 'plotly.js/lib/surface'

Plotly.register([scatter, scattergl, bar, heatmap, contour, surface])

export default Plotly
