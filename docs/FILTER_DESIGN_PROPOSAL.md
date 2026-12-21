# Filter design by attenuation target: proposal

21 December 2026. **Approved by Luigi on 21 December 2026**, with every recommendation under Decisions.

## What exists today

| | Preprocessing sidebar | Inspect > Filter tab |
| --- | --- | --- |
| Affects | every analysis | only its own raw/filtered plot |
| Types | high-pass, low-pass (both on = band-pass), notch | low, high, band-pass, band-stop, notch |
| Parameters | cutoff, order (2, 3, 4, 5, 6, 8), notch Q | cutoff(s), order 1-16 |
| Zero-phase | one switch for the chain, on by default | own switch, on by default |
| Response preview | linear gain on FFT/PSD (`/api/filter/response`) | none |

All cutoff filters are Butterworth in second-order sections. Rust (`signal.rs`) has Butterworth and Chebyshev I design; it has no Chebyshev II, no elliptic and no order estimation.

**Current cutoff convention:** the cutoff is the -3 dB point of a **single pass**. With zero-phase on, the data is attenuated 6 dB at the cutoff and the slope is that of twice the order. This stays unchanged.

## Proposed design

### Mode

Each filter gets a selector: **Cutoff and order** (default, unchanged) or **Attenuation target**. Target inputs:

- passband edge (Hz) and maximum passband loss (dB);
- stopband edge (Hz) and minimum stopband attenuation (dB);
- family.

Band-pass and band-stop take two passband and two stopband edges.

### What the dB values mean

They describe the **total effect on the data**. With zero-phase on, each pass is designed for half the dB values, because forward-backward filtering doubles them. With zero-phase off there is one pass and no halving. The UI and help say so: "Total, after forward and backward filtering".

### Families

Butterworth (default: flat passband, same as today), Chebyshev I (ripple in the passband), Chebyshev II (flat passband, ripple in the stopband) and elliptic (lowest order, ripple in both).

Orders from scipy for passband 5 Hz (3 dB), stopband 8 Hz (60 dB), sampled at 100 Hz:

| Family | Targets are total (proposed) | Targets are per pass |
| --- | ---: | ---: |
| Butterworth | 9 | 15 |
| Chebyshev I / II | 5 | 8 |
| Elliptic | 4 | 5 |

### Order

Chosen automatically as the minimum that meets the targets (`buttord`, `cheb1ord`, `cheb2ord`, `ellipord`), and shown with the achieved dB at every edge. No manual override in this mode: to fix the order, use Cutoff and order.

Limits, counted in poles (band filters have twice the listed order):

- above 20: warn about ringing and long edge transients;
- above 50: refuse, and suggest a wider transition band, less attenuation or another family.

For scale, passband 5 Hz (1 dB), stopband 5.5 Hz (80 dB) at 1000 Hz needs a Butterworth of order 60 (refused) and an elliptic of order 7.

A record too short for the forward-backward padding gets a plain message.

### Preview

A magnitude plot in dB of the total response. Forbidden regions for both requirements are shaded, and the achieved values are written out.

Optional **display floor**: Auto by default, in dB relative to 0 dB passband gain, display only, no refetch. When set, the plot says "Display floor -X dB (display only)". It never touches the data. The existing linear overlay on FFT/PSD stays as it is.

Home, Autoscale and double-click restore the floored view. Plotly gets copies of stored ranges.

### Other behaviour

- Filters are designed at the original sample rate (they run before resampling). Edges must be below that Nyquist. Warn if resampling then removes part of the passband.
- Trim, linked spectra, notch, the anti-alias filter and the integrate/differentiate cutoffs are unchanged.
- Choosing a cutoff from the PSD selection switches that step back to Cutoff and order.
- Saved sessions without the new fields open in Cutoff and order.
- Settings export: files that use a target are written as `DSPkit settings v2`. An older app would otherwise ignore the new fields and apply the cutoff filter without saying so.
- Preprocessing chips and reports state the target, family, order and achieved dB.

### Validation

Refuse with a message naming the field: non-finite or non-positive frequencies; an edge at or above Nyquist; a stopband edge on the wrong side of its passband edge; band edges out of order; passband loss <= 0; stopband attenuation <= passband loss.

## Implementation and checks

- Python: design functions in `dspkit/filters.py`, used by the app backend. The app imports the wheel in `DSPkit-app/vendor`, so the wheel has to be rebuilt and reinstalled.
- Rust, no new crates: Chebyshev II and elliptic prototypes (needs elliptic integrals and Jacobi functions), four order functions (band-stop needs a bounded 1-D minimiser) and a faithful port of scipy's section pairing. The present `zpk2sos` is simplified and I don't expect it to match for filters with finite zeros.
- Parity: order exact; response of the sections and filtered signals within 1e-9 relative. New cases in `parity.py` and `gui_parity.py`.
- Synthetic checks on both backends: measured gain at each edge, and tones at passband and stopband frequencies passed through the filter.
- Regression: outputs of the existing modes hashed before the change and compared bit for bit after.
- UI checked with real mouse input in a fresh tab, with the loaded bundle verified.

## Baseline, re-run before any change

342/342 Python API checks, 233/233 frontend tests, 103/103 GUI parity cases, 40/40 synthetic checks on each backend. All match the recorded numbers. The Rust run used the existing `target/debug/dspkit-gui.exe` of 17 December. The engine parity script (`parity.py`) was not run.

Side finding: the installed `dspkit` wheel predates the `sdof_response` sign fix (DSPkit 97fab2a), so rebuilding it brings that fix into the Python app.

## Decisions

1. **What do the dB targets refer to?** Decided: the total effect on the data.
2. **Where should the mode appear?** Decided: both places, with all four types in the Filter tab and high-pass and low-pass in Preprocessing. Band-stop would be Filter tab only.
3. **Which families?** Decided: all four, Butterworth default.
4. **Default passband loss?** Decided: 1 dB total (about 11 % amplitude). 3 dB is about 29 %.
5. **Order control?** Decided: automatic only, warn above 20 poles, refuse above 50.
