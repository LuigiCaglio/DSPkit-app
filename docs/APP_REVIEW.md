# DSPkit browser app review

Reviewed 5e051b2. Source inspection and 212 passing Node tests. The findings below are code paths to reproduce in the UI. FastAPI was unavailable, so the API and live interface were not tested.

## Follow-up verification

The original findings below describe the earlier build. The follow-up ran the Python API and Edge locally. The API passed 342 checks, including 40 synthetic signal checks in `tests/api/test_science.py`. The frontend passed 233 tests.

Resampling previously stretched timestamps to fit both endpoints. The output grid now starts at the input origin and advances by the reciprocal of the requested rate. An input endpoint between output samples is omitted. Tests cover alias suppression, filtering, spectral power and leakage, correlation lag, coherence, transfer estimates, time-frequency ridges, modal decomposition, damping and calculus operators. They exercise selected signals and parameter combinations. In particular, gain checks in the centre of a recording do not establish accuracy near padded boundaries.

### Local performance

Median warm Python timeseries request including JSON decoding, in milliseconds. Each case used six measured requests after one warm-up. The overview used a 2,000-point budget. Zoom moved a two-second window over a fourth-order 40 Hz low-pass result. Browser rendering and file import are outside these timings.

| Samples x channels | Overview before | Overview after | Zoom before | Zoom after |
| --- | ---: | ---: | ---: | ---: |
| 65,536 x 4 | 46.4 | 29.8 | 35.4 | 30.9 |
| 131,072 x 12 | 211.3 | 141.8 | 111.2 | 20.8 |

Run `tests/api/bench_explore.py` with a dedicated local test server URL. It creates synthetic recordings on that server.

### Working with intervals and peaks

In **Inspect > Time series**, click **Select range** and drag horizontally. Review the source sample count, then click **Analyse range**. This changes Trim to range for all analyses. Undo and Redo work in the sidebar. Both time endpoints are included when they coincide with source samples. The stored end index is exclusive. The selection uses the original time column and requires increasing timestamps.

Trimming occurs before resampling and filtering. Filters may produce new edge transients. For a preview that crops after processing, use **Link FFT + PSD** and zoom without applying a trim.

In **Spectral > FFT** or **PSD**, enable **Spectral cursor**. Click A for a frequency, period and displayed value. Click B for the absolute frequency difference. A third click starts a new pair. Save measurement keeps the readout in Notes.

Peak snapping finds the nearest strict local maximum within five bins. It keeps the clicked bin if there is no such peak or the display data have been thinned. Zoom in to inspect closely spaced peaks. Dashed guides mark expected multiples of A from 2x to 6x within the visible frequency range. These positions alone cannot establish that harmonics are present.

### Recording tools

Use **Channels > Manage** to set display names, colours, order and groups. Filtering the list by group limits the scope of All and None. Original column names remain available for data export. **Measure > Save measurement** stores the displayed values. **Notes** also accepts observations and includes saved entries in HTML reports. Notes and channel preferences belong to the saved session. Removing that session removes its notes. Importing settings leaves them in place.

## Keep the immediate overview

Seeing a waveform beside its PSD makes it easy to relate a transient to a broad spectrum. Keep the automatic overview, the FDD input warning, segment advice and the restored-settings indicator. These help people evaluate a result while looking at it. Keep local processing and per-file preferences.

## Fix first

1. **Isolate sample rates between files.** In frontend/src/App.svelte lines 479-507, a file with no detected, implied or saved rate leaves fsManual unchanged. The manual label at line 1190 can therefore describe a value the user never entered for this file. Open a 200 Hz record, close it and load a fresh signal-only CSV. Repeat after a 500 Hz record. The second file should behave identically both times. Show sample index immediately and ask for Hz before displaying physical frequencies. Distinguish inferred, restored and confirmed rates.
2. **Prevent incomplete downloads.** In frontend/src/lib/PlotPanel.svelte lines 783-826 a null full-resolution response falls back to display points. Grid export skips failed cells. App.svelte lines 907-940 show the failure return values. Reuse the overlay export warning pattern at line 845. Test by failing a full-data request after plotting a long record, then failing just one channel in a grid. Neither should produce a normal CSV. Offer retry and identify affected channels. On success verify row and channel counts.
3. **Save the last edit on close.** App.svelte lines 449-466 schedule a save after 700 ms. Line 658 cancels it. Change a cutoff and immediately close the session, then reopen. Flush the pending snapshot for its original session before clearing state. Check HTTP status and show a retry option on failure.

## Next iteration

Put the rate source, active filters and selected channels together above the chart. Make each editable from there. Offer an analysis settings file alongside CSV so a colleague can repeat the calculation. Before adding transforms, test whether a new user can explain the units and reproduce an exported peak.

Extract sample-rate selection and export validation into independently tested functions. Add a browser test for switching records and exporting. Update tests/README.md to include npm ci in frontend because mat4.test.mjs imports gl-mat4 through Plotly.
