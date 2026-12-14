/**
 * The Plotly build this app needs: plotly's core plus the trace types the
 * charts in plotSpec.js use. plotly.js-dist-min ships every trace type
 * (maps, finance, polar, ...) in one pre-built file, which also hides the
 * packages inside it from the third-party notices.
 *
 * A new trace type must be registered here, or Plotly rejects it at draw
 * time with "trace type not found". Only SVG and canvas traces are used:
 * scattergl and the 3-D traces bring in packages under licenses other than
 * MIT, BSD and Apache (ISC, Zlib, ...), which the app does not ship.
 */
import Plotly from 'plotly.js/lib/core'
import scatter from 'plotly.js/lib/scatter'
import bar from 'plotly.js/lib/bar'
import heatmap from 'plotly.js/lib/heatmap'
import contour from 'plotly.js/lib/contour'

Plotly.register([scatter, bar, heatmap, contour])

export default Plotly
