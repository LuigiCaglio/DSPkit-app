# DSPkit

[![DOI](https://zenodo.org/badge/1175981676.svg)](https://doi.org/10.5281/zenodo.22257120)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

A **local web application** for **digital signal processing** of time series
data. Drop in a CSV and start looking — no script to write, no parameters to
guess before you see anything.

It runs entirely on your own machine: the interface is served by a local
process and opens in your browser, so nothing is uploaded anywhere.

Built on [DSPkit](https://github.com/LuigiCaglio/DSPkit), the signal-processing
library that does the maths.

![Overview: time series, PSD and FDD singular values, computed automatically on load](docs/images/overview.png)

*Load a file and this is what you get, without pressing anything.*

---

## Why

Signal processing is a loop: plot it, filter it, look again, change your mind.
Doing that in a notebook means re-running cells and re-typing parameters, and
the transforms that matter most for modal work — synchrosqueezing, Wigner-Ville,
FDD — each come from a different library with a different convention.

This puts the whole loop behind one interface, on one dataset, with one set of
axes and colours, so switching between two transforms is a comparison rather
than a porting exercise.

## What it does

**Reads your file without being told how.** Delimiter, header row, metadata
preamble, whether signals run down columns or across rows, which column is time,
and the sample rate implied by it — all detected on load and shown so you can
override any of it. Then it plots straight away.

| | |
|---|---|
| **Inspect** | Time series, data table |
| **Spectral** | FFT, Welch PSD, autoregressive PSD for records too short to average, peak detection with Q-factor, autocorrelation — with a check that says whether your segment length resolves the peaks *and* averages enough |
| **Cross-signal** | Cross-correlation, CSD, coherence |
| **Filtering** | High/low/band-pass, notch, detrend, zero-phase or causal, designed by cutoff and order or to an attenuation target — with the response drawn over the spectrum, and cutoffs pickable off the plot |
| **Time-frequency** | A linked **Explorer** over STFT, CWT, Wigner-Ville, smoothed-pseudo WVD and Fourier synchrosqueezing — click the surface to slice a spectrum or an envelope out of it |
| **Decomposition** | Hilbert instantaneous frequency, EMD, Hilbert-Huang |
| **Multi-channel** | Correlation and coherence matrices, multiple and partial coherence, the error spectrum — what no linear model can explain about one channel, in its own units — and Frequency Domain Decomposition (FDD/EFDD) for natural frequencies, mode shapes and damping |
| **Statistics** | Distributions, joint densities, covariance, Mahalanobis outliers, windowed statistics (RMS, crest factor, kurtosis, dominant frequency and spectral entropy per window) |


**Two files at once.** Pin any recent file as a reference and the spectral,
autocorrelation, response-spectrum, FDD and coherence tabs draw both on one
chart — solid for the open file, dotted for the reference, each channel keeping
its colour so you can pair them by eye. Channels are matched by name, and it
refuses rather than guessing when they do not line up.

![The linked Time-Frequency Explorer](docs/images/explorer.png)

*The Explorer: click the surface to slice a spectrum at that instant, or an
envelope at that frequency.*

![An STFT drawn as a rotatable 3D surface](docs/images/surface3d.png)

*The same surface in 3D — optional, and off by default. It shows the shape of a
ridge better than a heatmap does; the flat view is better for reading a value
off, since peaks hide what is behind them. Drag to rotate, scroll to zoom, hover
for the value at a point, and save the view with its PNG button.*

Per-channel physical units carry onto every axis. Sessions resume where you left
them. Any result exports to CSV.

## Explore a transient

1. Open **Inspect > Time series** and turn on **Link FFT + PSD**.
2. Drag horizontally across the waveform. The two spectra below use the
   visible interval. **Reset zoom** returns to the entire processed waveform.
3. Adjust a filter under **Signal > Preprocessing**. **Bypass** skips the
   whole chain, including trim and resampling. **Resume** restores it.
   **Undo** and **Redo** step through the last 50 preprocessing edits in
   this session. Opening a recording or importing settings starts a new history.
4. **Overlay** keeps the original and processed signals on one plot.
   **Compare** stacks them on a shared time axis with separate vertical scales.

The selection is local to the linked plots. Use **Trim to range** to restrict
the input to other analyses. Linked FFT and Welch PSD use all processed
samples within the visible time bounds, including both endpoints. Filtering
runs before selection. Display thinning and waveform normalization do not
change the values used for these spectra.

Both spectra use a Hann window. FFT spacing is the processed sample rate
divided by the selected sample count. Welch uses segments of roughly half
the selection, capped at 1024 samples, with 50% overlap. Very short selections
have limited frequency resolution. Check the recording's timing and sample
rate before interpreting peak frequencies.

## Filtering to an attenuation target

High-pass and low-pass under **Signal > Preprocessing**, and all four filter
types on the **Filtering** tab, offer two ways to design a filter. **Cutoff and
order** is the default and works as before. **Attenuation target** asks what the
filter has to achieve:

- the passband edge and the most it may lose there (default 1 dB);
- the stopband edge and the least it must attenuate there (default 60 dB);
- the family: Butterworth (default), Chebyshev I, Chebyshev II or elliptic.

The order is chosen for you. The dB values describe the total effect on the
data: with **Zero-phase** on, each of the two passes is designed for half. The
readout states the order and what was achieved at both edges. Above 20 poles it
warns, and above 50 it refuses and asks for a wider transition band.

**Show response** plots the designed filter in dB re 0 dB, with the regions the
requirement rules out shaded. **Display floor (dB)** only limits how far down
that plot goes. It never changes the filter or your data. Double-click or
**Reset view** returns to the full view.

This is different from the cutoff in **Cutoff and order** mode, which is the
-3 dB point of a single pass (-6 dB with zero-phase). Picking a range from a
spectrum sets a cutoff, so it switches that step back to cutoff mode. The
filter runs before resampling, at the recording's own sample rate.

## Changing the sample rate

**Resample** under Preprocessing runs last. Going down, a zero-phase low-pass
removes what the new rate cannot hold, then samples are taken on the new grid.

Going up, choose how the gaps are filled. **Smooth (band-limited)**, the
default, draws a windowed-sinc curve through your samples: they are kept
exactly, and tones below about 0.45 of the original rate keep their amplitude.
It can ring at sharp steps or spikes, is less accurate within 32 samples of
either end, and needs evenly spaced timestamps. A record with a gap or jitter
(a timestamp more than a tenth of a sample off the even grid, after the trim)
is upsampled linearly instead, and the app says so. **Linear** joins samples with
straight lines, which lowers high-frequency amplitudes (about 2 dB at a
quarter of the original rate) and adds false content above the original
Nyquist. Neither adds real information above it.

A saved analysis from before this choice existed reopens with **Linear**, so it
gives the same numbers as when it was saved.

## Getting started

**You need Python 3.10 or newer. Nothing else** — no git, no Node, no
`pip install`. The interface ships pre-built and the analysis library ships as
a bundled wheel.

### Windows

1. **[Download the ZIP](https://github.com/LuigiCaglio/DSPkit-app/archive/refs/heads/master.zip)** and extract it anywhere.
2. Double-click **`run_dspkit_app.bat`**.
3. Wait. The first run builds its own Python environment and installs what it
   needs — a couple of minutes, once. Later runs start in seconds.
4. Your browser opens on the app. Click **load an example** to try it on the
   bundled 2-DOF dataset, or drop a CSV of your own onto the panel.

Keep the black window open while you work; closing it quits the app. Nothing is
installed system-wide — everything lives in the extracted folder, and deleting
that folder removes it completely.

If Python is missing, the launcher says so and points you at the download.
You can also drag a data file straight onto `run_dspkit_app.bat` to open the app
on that file.

### macOS / Linux

```bash
python3 -m venv venv_dspkit
venv_dspkit/bin/pip install -r backend/requirements.txt
venv_dspkit/bin/python run.py
```

### If the port is busy

DSPkit serves on `http://127.0.0.1:8000`. That port is popular — Django,
`python -m http.server` and Jupyter all want it — so if something else has it,
the app quietly moves to the next free port and tells you which. Nothing to
configure.

To pin a port yourself:

```bash
python run.py --port 8123        # or set DSPKIT_PORT=8123
```

An explicitly requested port is never silently swapped: if it is taken, you get
an error rather than a surprise.

### Your own data

CSV, TSV or TXT. You do not need to prepare it: the delimiter, header row, any
metadata preamble, whether signals run down columns or across rows, which column
holds time and the sample rate it implies are all worked out on load and shown
back to you. If any of it is wrong, **File layout** in the sidebar overrides it.

### Changing the interface (developers only)

The built frontend is committed, so this is only needed if you edit it:

```bash
cd frontend && npm install && npm run build
```

## Tests

```bash
python tests/run_all.py     # 428 assertions, no third-party packages needed
```

The library has its own suite — `pytest tests/` in the
[DSPkit](https://github.com/LuigiCaglio/DSPkit) repo, 306 passing.

## Built with

FastAPI · Svelte 5 · Plotly · NumPy/SciPy, through
[DSPkit](https://github.com/LuigiCaglio/DSPkit).

Open work is tracked in [`TODO.md`](TODO.md).

## Licence

MIT — see [LICENSE](LICENSE). The built frontend bundles Plotly.js, Svelte and the packages they depend on, all under permissive licences; see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
