# DSPkit and OMAkit interface guidelines

Use DSPkit as a working reference for shared interactions. These are design recommendations for OMAkit. Its modal analysis workflows can keep their own terminology and plots.

## Start with the signal

Keep a compact sidebar for recording characteristics, selected channels and preprocessing. Put file layout, data quality details and infrequent settings behind a second tab. Keep actionable warnings visible until addressed. Leave routine help behind a keyboard-accessible question mark.

Keep everyday analyses visible. Let users open and pin advanced analyses without filling the tab bar. For OMAkit, choose the everyday set around its modal workflow. A stabilization diagram might deserve the space that DSPkit gives its waveform.

Keep names, colours, order, groups and units consistent across panels. Preserve original column identities in data and exports. Carry aliases and group membership with the recording. Keep observations and measurements with their source session, including the recorded values and processing context. Never transfer notes when importing processing settings.

## Fit and focus

- Size the chart from the remaining workspace after navigation, controls and toolbars. Observe the actual chart container for changes. Preserve axis ranges and legend visibility during resize.
- Start fitted at each new mount. Allow manual resizing while exploring. **Fit** restores the panel layout and leaves the data zoom intact. Double-clicking a handle resets that divider.
- Give the primary plot the upper row. Use two complementary plots below. Overview uses time series above PSD and FDD. Linked inspection uses time series above FFT and PSD. Keep the output-only FDD assumption and channel identities visible near the diagram.
- Centre the lower divider initially. Allow a 30 to 70 percent split. Stack lower plots below 640 CSS pixels of available plot width. Let long grids, result tables and very short windows scroll. Never crop labels to hide scrolling.
- Use the expand icon or F to focus a figure. Prefer the hovered plot, then the keyboard-focused plot, then the first plot. Escape restores the workspace. Keep keyboard focus out of hidden controls. Ignore letter shortcuts while editing text.
- On 3D surfaces, keep native camera controls. Share focus mode with 2D plots.

## Cartesian navigation

| Gesture | Behaviour |
| --- | --- |
| Wheel over data | Zoom X around the pointer |
| Shift + wheel | Zoom Y around the pointer and leave Auto Y |
| Alt + wheel | Leave scrolling to the container |
| Ctrl or Command + wheel | Leave browser zoom alone |
| Left drag | Zoom a rectangle unless an explicit selection tool is active |
| Right drag | Pan unlocked axes |
| Double-click plot | Reset the data view |
| Auto Y | Fit each supported vertical axis to visible line samples |

Auto Y is optional. Ignore hidden channels, nonfinite values, and nonpositive values on log axes. Pad logarithmic ranges in decades. Preserve direction on reversed axes. Leave empty ranges unchanged. Keep fixed axes locked during a horizontal range selection. Never make zoom or focus modify the preprocessing chain.

## Selection and scientific context

Zoom to inspect. Apply a trim only through an explicit action with Undo. In DSPkit, **Analyse range** maps the displayed clock back to original sample indices before processing. Linked spectra instead crop the processed signal. Keep this distinction clear because filters and resampling can change interval edges.

Use A and B for measurements. Label frequency, period, amplitude or density and units. Harmonic guides are expected multiples. In OMAkit keep a cursor guide, a candidate peak and an accepted mode visually distinct. A cursor click alone should never accept a structural mode.

## Implementation and review

Use the theme tokens from `frontend/src/app.css` and `frontend/src/lib/theme.svelte.js`. Match compact control sizing, typography, focus outlines and contrast across themes. The working reference lives in `frontend/src/lib/` in DSPkit-app.

| File | Responsibility |
| --- | --- |
| PlotCanvas.svelte | Focus, plot resizing, legend state and Auto Y |
| plotNavigation.js | Pointer interactions and axis calculations |
| PlotPanel.svelte | Arrangement, linked analyses and shortcuts |
| ResizablePane.svelte | Manual sizing, keyboard controls and reset |
| ChannelSelect.svelte and PreprocessPanel.svelte | Channel identity, units and processing controls |

Before adopting these conventions in OMAkit, inspect its existing code and preserve domain-specific tools. Test at 1280 by 720, a larger desktop size and a narrow window. Check axis titles and legends, changing channel counts, opening controls, resizing both dividers, focus and exit, hidden traces, resetting zoom, and unchanged numerical results. Keep pointer tests separate from numerical tests.
