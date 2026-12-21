"""
DSPkit-app — FastAPI backend
"""

from __future__ import annotations

import csv
import io
import json
import os
import threading
import time
import uuid
import warnings
from pathlib import Path
from typing import Optional

import numpy as np
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from scipy.signal import get_window

import dspkit as dsp


def _finite_or_none(o):
    """Replace NaN / inf floats anywhere in a JSON-able structure with None."""
    if isinstance(o, float):
        return o if np.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite_or_none(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite_or_none(v) for v in o]
    return o


class SafeJSONResponse(JSONResponse):
    """JSON has no NaN. The default encoder raises on one *after* the endpoint
    has returned, outside its error handling, and the page then saw a
    plain-text 500 ("could not reach DSPkit"). Here a NaN or inf anywhere in a
    response becomes null. The fast path is unchanged; the walk only runs when
    the plain encode fails."""

    def render(self, content) -> bytes:
        try:
            return super().render(content)
        except ValueError:
            return super().render(_finite_or_none(content))


app = FastAPI(title="DSPkit GUI API", default_response_class=SafeJSONResponse)

_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── static frontend (production) ─────────────────────────────────────────────
_DIST = Path(__file__).parent.parent / "frontend" / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    async def serve_index():
        return FileResponse(_DIST / "index.html")


# ─── launch target ────────────────────────────────────────────────────────────
#
# A file named on the command line (`run.py data.csv`, or dropping a CSV on the
# launcher). The UI asks for it once on mount and opens it, which is what makes
# double-clicking the *data* rather than the app work.


@app.get("/api/launch-target")
async def launch_target():
    # Consumed on first read: a later reload should restore whatever the user
    # last had open, not jump back to the file the app happened to start on.
    path = os.environ.pop("DSPKIT_OPEN_FILE", "") or ""
    if path and Path(path).is_file():
        return {"path": str(Path(path).expanduser().resolve())}
    return {"path": None}


# ─── joint KDE ────────────────────────────────────────────────────────────────

_KDE_MAX_POINTS = 5000
_KDE_GRID = 80


def _joint_kde(x: np.ndarray, y: np.ndarray, masses: list[float]) -> dict:
    """
    Smooth 2-D density plus iso-probability contour levels.

    The levels enclose a stated share of the data rather than sitting at round
    density values, because "90% of the samples fall inside this ring" is the
    thing you actually want to read off a joint distribution. A density of
    0.0037 is not.

    Note for anyone reading these as sigma contours: in 2-D the ellipse at one
    standard deviation encloses about 39% of the mass, not 68%. That is why the
    defaults are stated as masses.

    The KDE is fitted on at most _KDE_MAX_POINTS samples. gaussian_kde costs
    O(n_fit * n_grid) per evaluation, and a full vibration record against an
    80x80 grid is hundreds of millions of operations for a picture that a
    thinned sample renders identically.
    """
    from scipy.stats import gaussian_kde

    xy = np.vstack([np.asarray(x, float), np.asarray(y, float)])
    xy = xy[:, np.all(np.isfinite(xy), axis=0)]
    n = xy.shape[1]
    if n < 10:
        raise ValueError("Not enough usable samples to estimate a density — at least 10 are needed.")

    fitted = xy
    if n > _KDE_MAX_POINTS:
        idx = np.linspace(0, n - 1, _KDE_MAX_POINTS).astype(int)
        fitted = xy[:, idx]

    # X against itself, or two channels in exact proportion, puts every point on
    # a line: the covariance is singular and there is no 2-D density to estimate.
    # That is a legitimate thing to ask for here (the UI allows X = Y), so the
    # histogram is still worth returning -- the caller treats a None as "no
    # contours" rather than as a failed request.
    try:
        kde = gaussian_kde(fitted)
    except np.linalg.LinAlgError:
        return None
    gx = np.linspace(xy[0].min(), xy[0].max(), _KDE_GRID)
    gy = np.linspace(xy[1].min(), xy[1].max(), _KDE_GRID)
    GX, GY = np.meshgrid(gx, gy)
    Z = kde(np.vstack([GX.ravel(), GY.ravel()])).reshape(GX.shape)

    # A density level enclosing mass m: sort the grid densities high to low and
    # walk down until the cumulative (density * cell area) reaches m.
    cell = (gx[1] - gx[0]) * (gy[1] - gy[0])
    flat = np.sort(Z.ravel())[::-1]
    cumulative = np.cumsum(flat) * cell
    total = cumulative[-1] if cumulative[-1] > 0 else 1.0

    levels = []
    for m in masses:
        m = float(m)
        if not 0 < m < 1:
            continue
        i = int(np.searchsorted(cumulative, m * total))
        i = min(i, len(flat) - 1)
        levels.append({"mass": m, "level": float(flat[i])})

    return {
        "x": to_list(gx),
        "y": to_list(gy),
        "z": to_list(Z),
        "levels": levels,
        "n_fitted": int(fitted.shape[1]),
        "n_total": int(n),
    }


# ─── error messages ───────────────────────────────────────────────────────────
#
# Endpoints used to report `f"{type(e).__name__}: {e}"`. That is fine when you
# wrote the code and reads as a crash to anyone else. Errors we raise ourselves
# are already sentences and pass through untouched; the ones that surface from
# numpy/scipy get translated, and anything genuinely unexpected keeps its
# technical text after a plain-language lead so a bug report is still possible.

import re as _re

_TRANSLATIONS: "list[tuple]" = [
    (_re.compile(r"nperseg\s*=\s*(\d+) is greater than input length\s*=?\s*(\d+)", _re.I),
     lambda m: (f"The analysis window ({m.group(1)} samples) is longer than the signal "
                f"({m.group(2)} samples). Use a shorter window, or select a longer "
                f"stretch of data.")),
    (_re.compile(r"singular matrix|data appears to lie in a lower-dimensional", _re.I),
     lambda m: ("These channels are too closely related to separate — the data lies on a "
                "line rather than spreading out. Try channels that are not copies or exact "
                "multiples of each other.")),
    (_re.compile(r"(array must not contain|contains) (infs|nan)", _re.I),
     lambda m: ("This channel contains gaps or non-numeric values (NaN or infinity). "
                "Check the file, or window the analysis to a clean stretch.")),
    (_re.compile(r"object of type .* has no len|index \d+ is out of bounds", _re.I),
     lambda m: ("A channel selection points past the end of the data. Reload the file, or "
                "reselect the channels in the sidebar.")),
    (_re.compile(r"Digital filter critical frequencies must be 0 < Wn < 1|must be less than", _re.I),
     lambda m: ("A filter cutoff is outside the usable range. It has to be above 0 and below "
                "half the sample rate (the Nyquist frequency).")),
    (_re.compile(r"memory", _re.I),
     lambda m: ("Not enough memory for this analysis at the current settings. Resample to a "
                "lower rate, or window the signal to a shorter stretch.")),
]


def friendly_error(exc: Exception, unexpected: bool = False) -> str:
    """
    A sentence a stranger can act on, rather than a Python repr.

    Our own ValueErrors are written as guidance already, so they are returned
    unchanged. Anything else is matched against known library failures, and
    what is left keeps its technical text after a plain lead.
    """
    text = str(exc).strip()

    for pattern, render in _TRANSLATIONS:
        m = pattern.search(text)
        if m:
            return render(m)

    # Our own messages end in a full stop or read as guidance; library messages
    # are usually a bare fragment. Passing ours through keeps them as written.
    if isinstance(exc, ValueError) and text and text[0].isupper() and len(text) > 15:
        return text

    if unexpected:
        return (f"Something went wrong running this analysis. "
                f"Technical detail: {type(exc).__name__}: {text}")
    return (f"This analysis could not run with the current settings. "
            f"Technical detail: {type(exc).__name__}: {text}")


# ─── health ───────────────────────────────────────────────────────────────────


@app.get("/api/health")
async def health():
    """
    Identity marker, so the launcher can tell a running DSPkit from some other
    process holding the same port. Checking a normal endpoint is not enough:
    any HTTP server answers *something*, and a 404 was being read as "DSPkit is
    already running".
    """
    return {"app": "dspkit-app", "ok": True,
            "restartable": os.environ.get("DSPKIT_SUPERVISED") == "1"}


# ─── force stop ───────────────────────────────────────────────────────────────
#
# A computation running in a worker thread cannot be interrupted from Python:
# numpy and scipy hold the thread until they return, and aborting the HTTP
# request only stops the browser waiting for it. The one reliable stop is to
# end the process. run.py starts the server as a child and restarts it at once
# when it exits with ENGINE_RESTART_CODE; sessions come back from disk on the
# next request (get_session rehydrates), so the open record survives. Every
# computation in flight, in every tab, is dropped, and the in-memory caches go.

ENGINE_RESTART_CODE = 75


@app.post("/api/engine/stop")
async def engine_stop(request: Request):
    # async on purpose: it runs on the event loop, so it is served even when
    # every threadpool worker is stuck in a computation.
    _require_local_origin(request)
    if os.environ.get("DSPKIT_SUPERVISED") != "1":
        raise HTTPException(
            status_code=409,
            detail="This server was not started by run.py, so nothing would "
                   "restart it. Stop it from its terminal instead.")
    # Exit just after the response has gone out.
    threading.Timer(0.3, lambda: os._exit(ENGINE_RESTART_CODE)).start()
    return {"stopping": True}


# ─── about ────────────────────────────────────────────────────────────────────
_MANIFEST = Path(__file__).parent.parent / "manifest.json"


@app.get("/api/about")
async def about():
    """
    Versions as they are at runtime, for the About dialog. The library version
    is read from the dspkit actually imported rather than written down
    anywhere, so a stale venv shows up as a stale version instead of hiding.
    """
    import platform
    import scipy

    try:
        app_version = json.loads(_MANIFEST.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        app_version = None
    return {
        "app_version": app_version,
        "dspkit_version": getattr(dsp, "__version__", None),
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
        "scipy_version": scipy.__version__,
    }


# ─── example data ─────────────────────────────────────────────────────────────
_EXAMPLE_FILE = Path(__file__).parent.parent / "example_data" / "2dof_vibration.csv"


@app.get("/api/example-data")
async def example_data_list():
    """Return list of available example datasets."""
    examples = []
    if _EXAMPLE_FILE.exists():
        examples.append({
            "id": "2dof_vibration",
            "name": "2-DOF Vibration (5ch)",
            "description": "Two-mass spring-damper system under white noise. f1~10 Hz, f2~25 Hz. Columns: time, x1, x2, force1, force2.",
            "filename": _EXAMPLE_FILE.name,
        })
    return {"examples": examples}


@app.get("/api/example-data/{example_id}")
async def example_data_download(example_id: str):
    """Download an example dataset as a file."""
    if example_id == "2dof_vibration" and _EXAMPLE_FILE.exists():
        return FileResponse(_EXAMPLE_FILE, filename=_EXAMPLE_FILE.name, media_type="text/csv")
    raise HTTPException(status_code=404, detail=f"Example '{example_id}' not found")


# ─── file parsing ─────────────────────────────────────────────────────────────


def to_list(arr) -> list:
    """Array to JSON-safe list. NaN and +/-inf become None (JSON null).

    JSON has no NaN, and the response encoder refuses it *after* the endpoint
    has returned, outside its try block: one NaN anywhere (an EFDD damping
    that could not be fitted, a 0/0 coherence) turned the whole response into
    a plain-text 500, which the page reported as "could not reach DSPkit".
    Null draws as a gap in a plot and as a dash in a table.
    """
    a = np.asarray(arr)
    if np.iscomplexobj(a):
        a = np.abs(a)
    if a.dtype.kind == "f":
        bad = ~np.isfinite(a)
        if bad.any():
            o = a.astype(object)
            o[bad] = None
            return o.tolist()
    return a.tolist()


# ─── display decimation ───────────────────────────────────────────────────────
#
# A chart is about 1500 pixels wide; a record can be millions of samples. Every
# endpoint that returns one number per sample used to send all of them, and the
# frontend threw away 96% on arrival. Thinning here instead means the bytes are
# never serialised, never sent and never parsed.
#
# The rule is the same one `downsampleXY` uses in `plotSpec.js`, and it must
# stay the same: **min and max of each bin, never a stride.** Taking every k-th
# sample deletes whatever falls between the samples it keeps, which on a
# spectrum means a narrow resonance can be absent from the plot with nothing on
# screen to say so.

DEFAULT_MAX_POINTS = 8000
_MIN_POINTS_PER_CHANNEL = 1000


def _decimate_indices(n: int, max_points: int) -> Optional[np.ndarray]:
    """
    Indices to keep: the argmin and argmax of each bin, in ascending order.

    Returns None when the series already fits, so callers can skip the copy.
    """
    if max_points <= 0 or n <= max_points:
        return None
    bins = max(1, max_points // 2)
    edges = np.linspace(0, n, bins + 1).astype(np.int64)
    return edges


def _view_window(x, series, start, end):
    """Cut a sorted axis and its series to [start, end], plus one point either
    side so the line runs to the edge of the chart. None means unbounded."""
    if start is None and end is None:
        return x, series
    lo = 0 if start is None else int(np.searchsorted(x, start, "left"))
    hi = len(x) if end is None else int(np.searchsorted(x, end, "right"))
    lo = max(0, min(lo - 1, len(x) - 1))
    hi = max(lo + 1, min(hi + 1, len(x)))
    return x[lo:hi], [s[lo:hi] for s in series]


def decimate_xy(
    x: np.ndarray,
    ys: "list[np.ndarray]",
    max_points: int = DEFAULT_MAX_POINTS,
    drivers: "Optional[list[int]]" = None,
) -> "tuple[np.ndarray, list[np.ndarray], bool]":
    """
    Thin `x` and every series in `ys` onto one shared set of sample indices.

    Returns ``(x_out, ys_out, decimated)``. Every series in `ys` is sampled at
    the same indices; `drivers` restricts which of them get to choose those
    indices (see below).

    **One shared index set for every channel**, chosen from the *union* of what
    each channel wants to keep. Decimating channels independently would put them
    on different x grids, and a chart that draws two channels against slightly
    different time bases is quietly lying about their relative timing.

    ``max_points`` is a budget for the *union*, so it is split between the
    channels that choose indices: each gets ``max_points / k`` of its own
    extremes, and is drawn at everyone's. Giving each channel the whole budget
    let the union reach ``k * max_points`` -- six independent noise channels of
    247k samples came back as 40,025 points each, 240k in all, which the
    browser could not pan or zoom smoothly. Splitting still cannot lose a peak
    (every bin keeps its extremes), it only widens the bins; a floor keeps them
    from getting so wide that a many-channel plot turns to blocks.
    """
    n = len(x)
    # `drivers` names the series whose extremes are worth keeping. A spectrum's
    # amplitude qualifies — its peaks are the reason the chart exists. Its phase
    # does not: phase extremes are arbitrary, and letting them choose indices
    # would spend the budget on noise. Phase is then sampled wherever amplitude
    # chose, which also keeps the two aligned, as a phase read off a different
    # bin from its magnitude is worse than useless.
    chosen = ys if drivers is None else [ys[i] for i in drivers]
    if max_points <= 0 or n <= max_points:
        return x, ys, False
    per_channel = max(_MIN_POINTS_PER_CHANNEL, max_points // max(1, len(chosen)))
    edges = _decimate_indices(n, min(max_points, per_channel))

    # Bins from linspace differ by at most one sample. Batch bins of each
    # width to preserve first-extremum tie breaking without a loop per bin.
    widths = np.diff(edges)
    groups = [(w, edges[:-1][widths == w]) for w in np.unique(widths) if w > 0]
    indices = []
    for y in chosen:
        a = np.asarray(y)
        for width, starts in groups:
            windows = np.lib.stride_tricks.sliding_window_view(a, int(width))
            batch = max(1, 262144 // int(width))
            for offset in range(0, len(starts), batch):
                pos = starts[offset:offset + batch]
                bins = windows[pos]
                indices.extend((pos + bins.argmin(axis=1), pos + bins.argmax(axis=1)))
    idx = np.unique(np.concatenate(indices)) if indices else np.empty(0, dtype=np.int64)
    return x[idx], [np.asarray(y)[idx] for y in ys], True


def detect_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t; ")
        return dialect.delimiter
    except csv.Error:
        return ","


def _is_mat(content: bytes) -> bool:
    """MATLAB v5-v7.3 files all open with this text header, whatever they're named."""
    return content[:6] == b"MATLAB"


def _parse_mat(content: bytes) -> dict:
    """
    A .mat file, read by dspkit.load_mat.

    The file says which axis is time and usually the sample rate and channel
    names, so none of the delimited-text guessing applies -- orientation and
    header row are ignored. The rate travels with the parse so autodetect can
    hand it on as if a time column had been found.
    """
    rec = dsp.load_mat(content)
    return {
        "column_names": [str(n) for n in rec.channel_names],
        "data": rec.data,
        "n_samples": rec.n_samples,
        "n_columns": rec.n_channels,
        "fs": rec.fs,
        "t0": rec.t0,
        "mat_sources": rec.sources,
    }


_EDGE_ROWS_MAX = 20


def _modal_width(widths: "list[int]") -> int:
    return max(set(widths), key=lambda w: (widths.count(w), w))


def _trim_edge_rows(numeric_rows: list, row_names: list) -> tuple:
    """Drop at most _EDGE_ROWS_MAX rows of a non-dominant width, and only
    before the first or after the last row of the dominant width."""
    widths = [len(r) for r in numeric_rows]
    if len(set(widths)) <= 1:
        return numeric_rows, row_names
    w = _modal_width(widths)
    start = widths.index(w)
    end = len(widths) - widths[::-1].index(w)
    if start + (len(widths) - end) > _EDGE_ROWS_MAX or any(x != w for x in widths[start:end]):
        return numeric_rows, row_names
    return numeric_rows[start:end], (row_names[start:end] if row_names else row_names)


def parse_file(content: bytes, orientation: str = "columns", header_row: int = -1) -> dict:
    """
    Parse CSV / TSV / TXT content, or a MATLAB .mat file.

    orientation : "columns"      each column is a signal (default)
                  "rows"         each row is a signal
                  "rows_labeled" each row is a signal, and its first field is
                                 that signal's name -- the row-orientation
                                 equivalent of a header row, and common in
                                 exported data
    header_row  : -1 = no header; >=0 = row index of column names
                  (all rows before it are skipped as metadata/comments)
    Returns dict with column_names, data (n_signals, n_samples), n_samples, n_columns.
    """
    if _is_mat(content):
        return _parse_mat(content)

    text = content.decode("utf-8-sig")
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        raise ValueError("This file has no content in it.")

    sample_start = max(0, header_row if header_row >= 0 else 0)
    sample = "\n".join(lines[sample_start : sample_start + 20])
    delimiter = detect_delimiter(sample)

    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    all_rows = list(reader)

    column_names: Optional[list[str]] = None
    if header_row >= 0 and header_row < len(all_rows):
        column_names = [c.strip() for c in all_rows[header_row]]
        data_rows = all_rows[header_row + 1 :]
    else:
        data_rows = all_rows

    labelled = orientation == "rows_labeled"
    numeric_rows: list[list[float]] = []
    row_names: list[str] = []
    for row in data_rows:
        if not row or row[0].strip().startswith("#"):
            continue
        # In a labelled file the first field names the row rather than holding
        # data, so it is set aside before the rest is parsed as numbers.
        name, values = (row[0].strip(), row[1:]) if labelled else (None, row)
        try:
            numeric_rows.append([float(v.strip()) for v in values if v.strip()])
        except ValueError:
            continue
        if labelled:
            row_names.append(name)

    if not numeric_rows:
        raise ValueError("No numbers could be read from this file. If it is a CSV, check the delimiter and whether the data starts after a header or preamble — File layout in the sidebar overrides what was detected.")

    # Ragged rows would make an object array rather than a 2-D one, and every
    # downstream index would then fail somewhere far from the cause.
    # A few rows of another width at the very edges of the data are not data:
    # a numeric metadata line in a preamble ("dt:" then "0.000605" on its own,
    # as LabVIEW / DAQ exports write) or a final row cut short when logging
    # stopped. Those are dropped. Raggedness *inside* the block still refuses,
    # because there the delimiter or the layout is genuinely wrong.
    if orientation == "columns":
        numeric_rows, row_names = _trim_edge_rows(numeric_rows, row_names)
    widths = {len(r) for r in numeric_rows}
    if len(widths) > 1:
        raise ValueError(
            f"Rows have differing lengths ({min(widths)}-{max(widths)} values). "
            "Check the delimiter and whether some rows carry a label."
        )

    data = np.array(numeric_rows)  # (n_file_rows, n_file_cols)

    if labelled and row_names and not column_names:
        column_names = row_names

    if orientation == "columns":
        data = data.T  # → (n_signals, n_samples)

    n_signals, n_samples = data.shape

    if column_names is None:
        column_names = [f"Signal {i+1}" for i in range(n_signals)]
    elif len(column_names) < n_signals:
        column_names += [f"Signal {i+1}" for i in range(len(column_names), n_signals)]
    elif len(column_names) > n_signals:
        column_names = column_names[:n_signals]

    return {"column_names": column_names, "data": data, "n_samples": n_samples, "n_columns": n_signals}


# ─── auto-detection ───────────────────────────────────────────────────────────


def _as_floats(row: list[str]) -> Optional[list[float]]:
    """Parse a row as floats, or None if any non-empty field isn't numeric."""
    vals = []
    for tok in row:
        tok = tok.strip()
        if not tok:
            continue
        try:
            vals.append(float(tok))
        except ValueError:
            return None
    return vals or None


_UNIFORM_CV_MAX = 1e-3


def _interval_stats(d: np.ndarray) -> dict:
    """
    Describe a column's sample intervals well enough to judge a near-miss.

    The question a rejected time column raises is always the same: is this a
    genuine gap in the record, or float noise in a written-out time vector that
    happens to sit just over the threshold? The median-vs-extremes spread and
    the count of intervals that stray from the median answer it directly; the
    coefficient of variation alone does not, because one dropout and pervasive
    jitter can produce the same number.
    """
    med = float(np.median(d))
    mean = float(d.mean())
    cv = float(d.std()) / mean if mean > 0 else float("inf")
    irregular = int(np.count_nonzero(np.abs(d - med) > 0.01 * abs(med))) if med else 0
    return {
        "median_dt": med,
        "min_dt": float(d.min()),
        "max_dt": float(d.max()),
        "cv": cv if np.isfinite(cv) else None,
        "n_irregular": irregular,
        "n_intervals": int(d.size),
        "implied_fs": (1.0 / med) if med > 0 else None,
    }


def _detect_time_col(
    data: np.ndarray, max_check: int = 5000,
) -> "tuple[int, Optional[float], Optional[dict]]":
    """
    Find a column that looks like a time vector: strictly increasing with
    near-uniform spacing. Returns (col_index, fs, rejection).

    Uniformity is judged by the coefficient of variation of the sample
    intervals, which tolerates float round-off in a written-out time column
    but rejects a merely monotonic data channel (e.g. a drifting sensor).

    `rejection` describes the closest column that *nearly* qualified, or None if
    nothing came close. Returning only (-1, None) — as this used to — meant a
    record with one dropped sample was indistinguishable from a record with no
    time column at all, and both landed silently on the manual default of
    1000 Hz. Every frequency axis in the app is then wrong by whatever ratio
    that happens to be, with nothing on screen saying so.
    """
    n_sig, n_samp = data.shape
    if n_samp < 3:
        return -1, None, None

    best: Optional[dict] = None

    def consider(candidate: dict) -> None:
        # Rank near-misses by how time-like they are: a strictly increasing
        # column that merely jitters is a far better candidate than one that
        # jumps backwards, which is usually just a data channel.
        nonlocal best
        rank = (candidate["positive_fraction"], -candidate.get("cv_rank", 0.0))
        if best is None or rank > best["_rank"]:
            best = {**candidate, "_rank": rank}

    for col in range(n_sig):
        t = data[col, :min(n_samp, max_check)]
        if not np.all(np.isfinite(t)):
            continue
        d = np.diff(t)
        if d.size < 2:
            continue

        positive = float(np.count_nonzero(d > 0)) / d.size
        if np.any(d <= 0):
            # Only worth reporting when it is otherwise convincingly a time
            # vector — a handful of backwards steps in an otherwise rising
            # column is a clock reset or a badly merged file, not a signal.
            if positive >= 0.99:
                forward = d[d > 0]
                consider({
                    "col": col,
                    "reason": "not_monotonic",
                    "positive_fraction": positive,
                    "n_backwards": int(np.count_nonzero(d <= 0)),
                    **(_interval_stats(forward) if forward.size else {}),
                })
            continue

        mean_d = float(d.mean())
        if mean_d <= 0 or not np.isfinite(mean_d):
            continue

        stats = _interval_stats(d)
        cv = stats["cv"]
        if cv is None or cv > _UNIFORM_CV_MAX:
            consider({
                "col": col,
                "reason": "non_uniform",
                "positive_fraction": positive,
                "cv_rank": cv or 0.0,
                "threshold_cv": _UNIFORM_CV_MAX,
                **stats,
            })
            continue

        fs = 1.0 / mean_d
        if np.isfinite(fs) and fs > 0:
            return col, float(fs), None

    if best is not None:
        best.pop("_rank", None)
        best.pop("cv_rank", None)
    return -1, None, best


_PRE_NAMES = {"channelnames", "channels", "names", "labels", "channellabels",
               "signalnames", "signals", "sensornames", "sensors"}
_PRE_DT = {"dt", "deltat", "ts", "samplinginterval", "sampleinterval", "timestep",
           "timeincrement", "increment", "wfincrement"}
_PRE_FS = {"fs", "samplerate", "samplingrate", "samplingfrequency", "samplefrequency",
           "scanrate", "srate"}


def _label(field: str) -> "tuple[str, str]":
    """A preamble field as (key, inline value): 'dt (s): 0.001' -> ('dt', '0.001')."""
    m = _re.search(r"[:=]", field)
    label, value = (field[:m.start()], field[m.end():]) if m else (field, "")
    label = _re.sub(r"[\(\[].*?[\)\]]", "", label)
    return _re.sub(r"[^a-z0-9]", "", label.lower()), value.strip()


def _preamble_names_row(pre: list, n_fields: int) -> int:
    """Index of the row after a 'channel names:' label holding one name per column."""
    for i, row in enumerate(pre[:-1]):
        fields = [t.strip() for t in row if t.strip()]
        if len(fields) == 1 and _label(fields[0])[0] in _PRE_NAMES:
            nxt = pre[i + 1]
            if _as_floats(nxt) is None and len([t for t in nxt if t.strip()]) == n_fields:
                return i + 1
    return -1


def _preamble_rate(pre: list) -> "tuple[Optional[float], Optional[str]]":
    """Sample rate stated in a preamble: 'dt:' / 'fs =' with the value inline,
    in the next field, or alone on the next line."""
    def num(t):
        try:
            v = float(str(t).strip())
            return v if np.isfinite(v) and v > 0 else None
        except ValueError:
            return None

    for i, row in enumerate(pre):
        fields = [t.strip() for t in row if t.strip()]
        if not fields:
            continue
        key, inline = _label(fields[0])
        if key not in _PRE_DT and key not in _PRE_FS:
            continue
        v = num(inline) if inline else None
        if v is None and len(fields) > 1:
            v = num(fields[1])
        if v is None and i + 1 < len(pre):
            nxt = [t.strip() for t in pre[i + 1] if t.strip()]
            if len(nxt) == 1:
                v = num(nxt[0])
        if v is not None:
            label = fields[0].rstrip(":= ").strip()
            return (1.0 / v if key in _PRE_DT else v), label
    return None, None


def autodetect(content: bytes) -> dict:
    """
    Work out how to read a file so the user doesn't have to.

    Returns {orientation, header_row, time_col, fs, delimiter}. Every value is
    a starting point the user can override in the UI — nothing here is binding.
    """
    if _is_mat(content):
        parsed = _parse_mat(content)
        return {
            "format": "mat",
            "orientation": "columns",
            "header_row": -1,
            "delimiter": None,
            "time_col": -1,
            "fs": round(parsed["fs"], 6) if parsed["fs"] else None,
            "time_col_rejected": None,
            "t0": parsed["t0"],
            # Which variable supplied what, so the UI can show its working.
            "mat_sources": parsed["mat_sources"],
        }

    text = content.decode("utf-8-sig", errors="replace")
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        raise ValueError("This file has no content in it.")

    delimiter = detect_delimiter("\n".join(lines[:20]))
    rows = list(csv.reader(io.StringIO("\n".join(lines[:200])), delimiter=delimiter))

    # The data starts at the first fully numeric row *of the dominant width*.
    # Taking simply the first numeric row stopped at a metadata value in a
    # preamble ("dt:" followed by "0.000605" alone on a line), and the file was
    # then refused as ragged.
    first_numeric = -1
    numeric = [(i, len(v)) for i, row in enumerate(rows)
               if row and not row[0].strip().startswith("#")
               and (v := _as_floats(row)) is not None]
    if numeric:
        w = _modal_width([n for _, n in numeric])
        first_numeric = next(i for i, n in numeric if n == w)

    # No fully numeric row. Before giving up, try again ignoring each row's
    # first field: a row-oriented export usually names each row, so every row
    # starts with a label and none of them parses as pure numbers.
    row_labelled = False
    if first_numeric == -1:
        for i, row in enumerate(rows):
            if len(row) > 2 and not row[0].strip().startswith("#")                     and _as_floats(row[1:]) is not None:
                first_numeric = i
                row_labelled = True
                break
    if first_numeric == -1:
        raise ValueError("No numbers could be read from this file. If it is a CSV, check the delimiter and whether the data starts after a header or preamble — File layout in the sidebar overrides what was detected.")

    # The line directly above the data is a header only if it is non-numeric
    # and has one field per data column.
    header_row = -1
    if first_numeric > 0 and not row_labelled:
        cand = rows[first_numeric - 1]
        n_data_fields = len([t for t in rows[first_numeric] if t.strip()])
        if _as_floats(cand) is None and len([t for t in cand if t.strip()]) == n_data_fields:
            header_row = first_numeric - 1

    # A preamble that labels its lines ("channel names:" then the names on the
    # next line, as DAQ exports do) names the channels even when that line is
    # not directly above the data.
    if header_row == -1 and first_numeric > 0 and not row_labelled:
        n_fields = len([t for t in rows[first_numeric] if t.strip()])
        header_row = _preamble_names_row(rows[:first_numeric], n_fields)

    # A labelled file is row-oriented by construction -- the label names the row,
    # so the row is the signal. No shape heuristic is needed or wanted.
    if row_labelled:
        orientation = "rows_labeled"
    else:
        # Signals are the short axis: real records have far more samples than channels.
        n_data_rows = sum(1 for r in rows[first_numeric:] if _as_floats(r) is not None)
        n_data_cols = len([t for t in rows[first_numeric] if t.strip()])
        # Only trust this when we've seen enough rows to tell the axes apart;
        # `rows` is capped at 200 lines, so a long file always reads as "columns".
        orientation = "rows" if n_data_cols > max(n_data_rows, 8) else "columns"

    detected = {
        "orientation": orientation,
        "header_row": header_row,
        "delimiter": delimiter,
        "time_col": -1,
        "fs": None,
        # Why a time column was rejected, when one nearly qualified. Carried all
        # the way to the UI: falling back to a typed-in sample rate is fine, but
        # it must never be silent.
        "time_col_rejected": None,
    }

    # Time column + sample rate, from an actual parse of the file.
    try:
        parsed = parse_file(content, orientation, header_row)
        time_col, fs, rejected = _detect_time_col(parsed["data"])
        detected["time_col"] = time_col
        detected["fs"] = round(fs, 6) if fs else None
        detected["time_col_rejected"] = rejected
    except ValueError:
        pass  # detection is best-effort; the user can still set these by hand

    # No time column: the preamble may state the rate ("dt:", "fs = ...").
    if not detected["fs"] and first_numeric > 0:
        rate, label = _preamble_rate(rows[:first_numeric])
        if rate:
            detected["fs"] = round(rate, 6)
            detected["fs_source"] = f'"{label}" in the file header'

    return detected


# ─── session store ────────────────────────────────────────────────────────────
#
# A file is uploaded and parsed once, then every analysis call refers to it by
# id. Before this, each plot re-uploaded and re-parsed the whole file.
#
# Sessions are also written to disk, because the alternative — a dict that dies
# with the process — meant every restart began by re-dropping the same file and
# re-typing the same settings. On disk a session is two files: `<sid>.json` with
# the metadata and the saved UI state, and `<sid>.bin` with the raw bytes. The
# bytes are only copied for uploads; a session opened from a path re-reads the
# original, so the store doesn't duplicate data that already exists.

_STATE_DIR = Path(os.environ.get("DSPKIT_STATE_DIR") or (Path.home() / ".dspkit-app"))
_SESSION_DIR = _STATE_DIR / "sessions"

_SESSIONS: "dict[str, dict]" = {}
# The analysis endpoints are plain `def`, so FastAPI runs them in its threadpool
# and a long computation no longer blocks every other request. That makes the
# session dict and the FFT/ACF caches shared between threads: this lock guards
# their mutation (insert, evict, re-parse swap). Parsing itself stays outside it.
_STATE_LOCK = threading.RLock()
_MAX_SESSIONS = 4    # parsed arrays held in RAM — these are the expensive ones
_MAX_RECENT = 12     # session records kept on disk


def _meta_path(sid: str) -> Path:
    return _SESSION_DIR / f"{sid}.json"


def _data_path(sid: str) -> Path:
    return _SESSION_DIR / f"{sid}.bin"


def _read_meta(sid: str) -> Optional[dict]:
    try:
        with open(_meta_path(sid), "r", encoding="utf-8") as fh:
            meta = json.load(fh)
        return meta if isinstance(meta, dict) else None
    except (OSError, ValueError):
        return None


def _write_meta(meta: dict) -> None:
    """Write a session record. Never fatal — a read-only home just loses recents."""
    try:
        _SESSION_DIR.mkdir(parents=True, exist_ok=True)
        path = _meta_path(meta["session_id"])
        tmp = path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(meta, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def _all_meta() -> "list[dict]":
    """Every session on disk, most recently opened first."""
    if not _SESSION_DIR.exists():
        return []
    metas = []
    for path in _SESSION_DIR.glob("*.json"):
        meta = _read_meta(path.stem)
        if meta and meta.get("session_id"):
            metas.append(meta)
    metas.sort(key=lambda m: m.get("opened_at", 0), reverse=True)
    return metas


def _forget_session(sid: str) -> None:
    with _STATE_LOCK:
        _SESSIONS.pop(sid, None)
    for path in (_meta_path(sid), _data_path(sid)):
        try:
            path.unlink()
        except OSError:
            pass


def _prune_recent() -> None:
    for meta in _all_meta()[_MAX_RECENT:]:
        _forget_session(meta["session_id"])


def _evict_ram() -> None:
    """Drop the oldest parsed arrays; the disk records they came from survive."""
    with _STATE_LOCK:
        while len(_SESSIONS) > _MAX_SESSIONS:
            _SESSIONS.pop(next(iter(_SESSIONS)))


def _source_mtime(source_path: Optional[str]) -> Optional[float]:
    if not source_path:
        return None
    try:
        return os.path.getmtime(source_path)
    except OSError:
        return None


def _load_raw(meta: dict) -> bytes:
    """
    The file's bytes, preferring the original on disk.

    Reading the source back means a session opened from a path picks up edits to
    that file, and that the store holds one copy of the data rather than two.
    """
    source_path = meta.get("source_path")
    if source_path:
        try:
            with open(source_path, "rb") as fh:
                return fh.read()
        except OSError:
            pass  # moved or deleted — fall through to the cached copy, if any
    try:
        with open(_data_path(meta["session_id"]), "rb") as fh:
            return fh.read()
    except OSError as e:
        raise HTTPException(
            status_code=410,
            detail=(
                f"'{meta.get('filename', 'The file')}' could not be re-read"
                + (f" from {source_path}" if source_path else "")
                + " — it may have been moved or deleted. Load it again."
            ),
        ) from e


def _new_session(
    raw: bytes,
    filename: str,
    orientation: str,
    header_row: int,
    source_path: Optional[str] = None,
) -> str:
    parsed = parse_file(raw, orientation, header_row)
    sid = uuid.uuid4().hex
    with _STATE_LOCK:
        _SESSIONS[sid] = {
            "raw": raw,
            "filename": filename,
            "orientation": orientation,
            "header_row": header_row,
            "parsed": parsed,
        }
        _evict_ram()

    # Only uploads need their bytes copied; a path-backed session re-reads them.
    if not source_path:
        try:
            _SESSION_DIR.mkdir(parents=True, exist_ok=True)
            with open(_data_path(sid), "wb") as fh:
                fh.write(raw)
        except OSError:
            pass
    _write_meta({
        "session_id": sid,
        "filename": filename,
        "source_path": source_path,
        "source_mtime": _source_mtime(source_path),
        "orientation": orientation,
        "header_row": header_row,
        "opened_at": time.time(),
        "n_columns": parsed["n_columns"],
        "n_samples": parsed["n_samples"],
        "ui": None,
    })
    _prune_recent()
    return sid


def get_session(session_id: str) -> dict:
    """
    A session's parsed data, re-reading from disk if it isn't in RAM.

    The rehydration path is what makes a restart invisible: the id the frontend
    remembered still resolves, so no reload is needed.
    """
    sess = _SESSIONS.get(session_id)
    if sess is not None:
        return sess

    meta = _read_meta(session_id)
    if meta is None:
        raise HTTPException(
            status_code=404,
            detail="Session expired or not found — reload the file.",
        )
    raw = _load_raw(meta)
    try:
        parsed = parse_file(raw, meta["orientation"], meta["header_row"])
    except (ValueError, TypeError, KeyError, IndexError) as e:
        raise HTTPException(
            status_code=422,
            detail=f"'{meta.get('filename', 'file')}' could not be re-read: {e}",
        ) from e
    sess = {
        "raw": raw,
        "filename": meta.get("filename", "data.csv"),
        "orientation": meta["orientation"],
        "header_row": meta["header_row"],
        "parsed": parsed,
    }
    with _STATE_LOCK:
        # Two requests can rehydrate the same session at once; keep the first.
        sess = _SESSIONS.setdefault(session_id, sess)
        _evict_ram()
    return sess


def _touch_session(sid: str, **fields) -> None:
    """Update a session's record in place, keeping it at the top of recents."""
    meta = _read_meta(sid)
    if meta is None:
        return
    meta.update(fields)
    meta["opened_at"] = time.time()
    _write_meta(meta)


def resolve_parsed(
    file: Optional[UploadFile],
    session_id: Optional[str],
    orientation: str,
    header_row: int,
) -> dict:
    """
    Get parsed data for a request: from the session cache when a session_id is
    given, otherwise by parsing an uploaded file (kept for direct API use).
    """
    if session_id:
        sess = get_session(session_id)
        with _STATE_LOCK:
            if orientation == sess["orientation"] and header_row == sess["header_row"]:
                return sess["parsed"]
        # Re-parse only if the caller asked for a different layout. Parsed
        # outside the lock, then the three fields swapped together.
        parsed = parse_file(sess["raw"], orientation, header_row)
        with _STATE_LOCK:
            sess["parsed"] = parsed
            sess["orientation"] = orientation
            sess["header_row"] = header_row
        return parsed
    if file is None:
        raise HTTPException(status_code=422, detail="Provide either session_id or a file upload.")
    # Sync read: this runs in the threadpool, not on the event loop.
    return parse_file(file.file.read(), orientation, header_row)


def extract_col(parsed: dict, col: int) -> np.ndarray:
    n = parsed["n_columns"]
    if col < 0 or col >= n:
        raise ValueError(f"Channel {col} is not in this file, which has {n} ({0}-{n-1}). Reload the file or reselect the channels.")
    return parsed["data"][col]


def get_signal_times_fs(
    parsed: dict, time_col: int, signal_col: int, fs: Optional[float]
) -> tuple[np.ndarray, Optional[np.ndarray], float]:
    """Return (x, times_or_None, fs)."""
    x = extract_col(parsed, signal_col)
    if time_col >= 0:
        t = extract_col(parsed, time_col)
        fs_calc = 1.0 / float(np.mean(np.diff(t)))
        return x, t, fs_calc
    if fs is not None and fs > 0:
        return x, None, float(fs)
    raise ValueError("The sample rate is unknown. Either pick the time column under File layout, or type the sample rate in hertz.")


# ─── preprocessing ────────────────────────────────────────────────────────────


class PreprocParams:
    """
    Preprocessing applied before every analysis, taken from query parameters.

    Bundled into one dependency because 27 endpoints need the identical set —
    listing them separately meant every new option had to be added in 27 places
    and passed positionally through two helpers.
    """

    def __init__(
        self,
        analysis_start: Optional[float] = Query(None),
        analysis_end: Optional[float] = Query(None),
        win_start: Optional[float] = Query(None),
        win_end: Optional[float] = Query(None),
        win_unit: str = Query("samples"),           # "samples" | "time"
        detrend_order: Optional[int] = Query(None), # 0 = mean, 1 = linear, n = poly
        hp_cutoff: Optional[float] = Query(None),
        hp_order: int = Query(4),
        lp_cutoff: Optional[float] = Query(None),
        lp_order: int = Query(4),
        notch_freq: Optional[float] = Query(None),
        notch_q: float = Query(30.0),
        zero_phase: bool = Query(True),
        # Frequency-domain integration / differentiation. Negative integrates,
        # positive differentiates, 0 does nothing: one control, because they are
        # the same operator with the sign of the exponent flipped.
        calculus_order: int = Query(0),
        calculus_hp: Optional[float] = Query(None),
        calculus_lp: Optional[float] = Query(None),
        calculus_taper: float = Query(0.0),   # fraction tapered at each end
        target_fs: Optional[float] = Query(None),
        # How to fill in samples when the target rate is above the recording's:
        # "sinc" (band-limited) or "linear". Ignored when going down.
        resample_method: str = Query("sinc"),
        # High-pass and low-pass designed from an attenuation target instead of
        # a cutoff and order. In "target" mode the cutoff is ignored.
        hp_mode: str = Query("cutoff"),             # "cutoff" | "target"
        hp_pass: Optional[float] = Query(None),
        hp_stop: Optional[float] = Query(None),
        hp_loss: float = Query(1.0),
        hp_atten: float = Query(60.0),
        hp_family: str = Query("butter"),
        lp_mode: str = Query("cutoff"),
        lp_pass: Optional[float] = Query(None),
        lp_stop: Optional[float] = Query(None),
        lp_loss: float = Query(1.0),
        lp_atten: float = Query(60.0),
        lp_family: str = Query("butter"),
    ):
        self.hp_mode, self.hp_pass, self.hp_stop = hp_mode, hp_pass, hp_stop
        self.hp_loss, self.hp_atten, self.hp_family = hp_loss, hp_atten, hp_family
        self.lp_mode, self.lp_pass, self.lp_stop = lp_mode, lp_pass, lp_stop
        self.lp_loss, self.lp_atten, self.lp_family = lp_loss, lp_atten, lp_family
        self.analysis_start = analysis_start
        self.analysis_end = analysis_end
        self.win_start = win_start
        self.win_end = win_end
        self.win_unit = win_unit
        self.detrend_order = detrend_order
        self.hp_cutoff = hp_cutoff
        self.hp_order = hp_order
        self.lp_cutoff = lp_cutoff
        self.lp_order = lp_order
        self.notch_freq = notch_freq
        self.notch_q = notch_q
        self.zero_phase = zero_phase
        self.calculus_order = calculus_order
        self.calculus_hp = calculus_hp
        self.calculus_lp = calculus_lp
        self.calculus_taper = calculus_taper
        self.target_fs = target_fs
        self.resample_method = resample_method


def filter_step_on(pp: "PreprocParams", step: str) -> bool:
    """Whether the high-pass ("hp") or low-pass ("lp") step has what it needs."""
    if getattr(pp, step + "_mode") == "target":
        return getattr(pp, step + "_pass") is not None and getattr(pp, step + "_stop") is not None
    cutoff = getattr(pp, step + "_cutoff")
    return cutoff is not None and cutoff > 0


def target_design(pp: "PreprocParams", step: str, fs: float) -> dsp.FilterDesign:
    """The design behind a preprocessing step in "target" mode."""
    return dsp.design_filter(
        "highpass" if step == "hp" else "lowpass", fs,
        getattr(pp, step + "_pass"), getattr(pp, step + "_stop"),
        getattr(pp, step + "_loss"), getattr(pp, step + "_atten"),
        getattr(pp, step + "_family"), pp.zero_phase)


def design_summary(d: dsp.FilterDesign) -> dict:
    """What a design is and what it achieves, for the UI and reports."""
    return {"kind": d.kind, "family": d.family, "order": d.order, "poles": d.poles,
            "passes": d.passes, "zero_phase": d.zero_phase,
            "passband": list(d.passband), "stopband": list(d.stopband),
            "passband_loss": d.passband_loss, "stopband_atten": d.stopband_atten,
            "passband_db": list(d.passband_db), "stopband_db": list(d.stopband_db),
            "warning": d.warning}


def anti_alias_cutoff(target_fs: float) -> float:
    """Low-pass cutoff applied before resampling down to `target_fs`."""
    return 0.4 * float(target_fs)


SINC_HALF_WIDTH = 32    # input samples used on each side of an output sample
SINC_BETA = 8.0         # Kaiser window shape, about 80 dB image rejection


def sinc_interpolate(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Band-limited interpolation of `x` at fractional sample positions `pos`.

    Kaiser-windowed sinc. Original samples come back unchanged, and content
    below about 0.45 of the input rate keeps its amplitude. Weights are scaled
    to sum to one, so a constant stays constant. The ends are extended by odd
    reflection, which continues both the value and the slope.
    """
    n, half = len(x), SINC_HALF_WIDTH
    pad = min(half, n - 1)
    ext = np.concatenate((2 * x[0] - x[pad:0:-1], x,
                          2 * x[-1] - x[-2:-pad - 2:-1]))
    ext = np.pad(ext, half - pad, mode="edge")
    offsets = np.arange(1 - half, half + 1)
    out = np.empty(len(pos))
    for a in range(0, len(pos), 65536):
        u = pos[a:a + 65536]
        base = np.floor(u).astype(np.int64)
        d = (u - base)[:, None] - offsets
        w = np.sinc(d) * np.i0(SINC_BETA * np.sqrt(np.maximum(0.0, 1 - (d / half) ** 2)))
        out[a:a + 65536] = (w * ext[base[:, None] + offsets + half]).sum(1) / w.sum(1)
    return out


EVEN_TOLERANCE = 0.1    # of one sample interval


def evenly_spaced(times: np.ndarray) -> bool:
    """Whether every timestamp sits close to a uniform grid between the ends.

    Band-limited interpolation assumes this. Comparing positions, not single
    intervals, lets timestamps rounded in a text file pass, while a gap or
    real jitter does not.
    """
    n = len(times)
    if n < 3:
        return True
    step = (times[-1] - times[0]) / (n - 1)
    grid = times[0] + step * np.arange(n)
    return bool(np.all(np.abs(times - grid) <= EVEN_TOLERANCE * step))


def trim_range(pp: "PreprocParams", fs: float, n: int) -> tuple[int, int]:
    """The samples [i0, i1) the trim keeps."""
    if pp.win_unit == "time":
        i0 = int((pp.win_start or 0.0) * fs) if pp.win_start is not None else 0
        i1 = int(pp.win_end * fs) if pp.win_end is not None else n
    else:  # samples
        i0 = int(pp.win_start) if pp.win_start is not None else 0
        i1 = int(pp.win_end) if pp.win_end is not None else n
    i0 = max(0, min(i0, n - 1))
    return i0, max(i0 + 1, min(i1, n))


def apply_preprocessing(
    x: np.ndarray,
    fs: float,
    times: Optional[np.ndarray],
    pp: PreprocParams,
) -> tuple[np.ndarray, float, np.ndarray]:
    """
    Apply preprocessing steps in order:
      1. Window (select time range)
      2. Detrend
      3. Notch
      4. High-pass filter
      5. Low-pass filter
      6. Resample (up or down)

    Detrending comes before the filters on purpose: a large DC offset or drift
    makes a high-pass ring badly at the edges of the record.

    Returns (x_processed, fs_processed, times_processed).
    """
    N = len(x)
    if times is None:
        times = np.arange(N) / fs

    # 1. Trim to a time range. Named 'window' in the API for compatibility, but
    #    it is a crop -- it selects samples, it does not multiply by a taper.
    if pp.win_start is not None or pp.win_end is not None:
        i0, i1 = trim_range(pp, fs, N)
        x = x[i0:i1]
        times = times[i0:i1]

    # 2. Detrend
    if pp.detrend_order is not None and pp.detrend_order >= 0:
        x = dsp.detrend(x, order=pp.detrend_order)

    # 3. Notch (mains hum and other fixed tones)
    if pp.notch_freq is not None and pp.notch_freq > 0:
        x = dsp.notch(x, fs, pp.notch_freq, q=pp.notch_q, zero_phase=pp.zero_phase)

    # 4. High-pass filter
    if filter_step_on(pp, "hp"):
        if pp.hp_mode == "target":
            x = target_design(pp, "hp", fs).apply(x)
        else:
            x = dsp.highpass(x, fs, pp.hp_cutoff, order=pp.hp_order, zero_phase=pp.zero_phase)

    # 5. Low-pass filter
    if filter_step_on(pp, "lp"):
        if pp.lp_mode == "target":
            x = target_design(pp, "lp", fs).apply(x)
        else:
            x = dsp.lowpass(x, fs, pp.lp_cutoff, order=pp.lp_order, zero_phase=pp.zero_phase)

    # 6. Integrate or differentiate.
    #
    # After the filters so the user's own band limits already apply, and before
    # resampling so the operator works at the rate the data was measured at.
    # Its own cutoffs are separate from the preprocessing ones: dividing by
    # omega needs a high-pass tight enough to stop drift blowing up, which is
    # usually not the high-pass you want on the signal itself.
    if pp.calculus_order:
        if pp.calculus_order < 0:
            x = dsp.integrate_fft(x, fs, order=-pp.calculus_order,
                                  hp_cutoff=pp.calculus_hp, lp_cutoff=pp.calculus_lp,
                                  taper_fraction=pp.calculus_taper)
        else:
            x = dsp.differentiate_fft(x, fs, order=pp.calculus_order,
                                      hp_cutoff=pp.calculus_hp, lp_cutoff=pp.calculus_lp,
                                      taper_fraction=pp.calculus_taper)

    # 7. Resample. Neither method shifts the signal in time. Going up, the
    # default is band-limited (windowed-sinc) interpolation; linear is there
    # on request, is what unevenly spaced timestamps get, and is what going
    # down uses after the anti-alias filter.
    #
    # Going down, low-pass first: interpolation alone keeps everything above the
    # new Nyquist and folds it into the band. On KW51 a 300 Hz mains line 55 dB
    # over the floor would land among the modes. The cutoff is 0.4 x the new
    # rate (the sidebar quotes the same figure); order 8,
    # zero-phase (so 16 in effect) is about 56 dB down by the frequencies that
    # would fold onto the pass band. Always zero-phase whatever the filter
    # setting: an anti-alias filter must not shift the signal in time.
    if pp.target_fs is not None and abs(pp.target_fs - fs) > 0.01:
        if pp.target_fs < fs:
            x = dsp.lowpass(x, fs, anti_alias_cutoff(pp.target_fs), order=8, zero_phase=True)
        # A target rate fixes the step. Never stretch the grid to span both
        # input endpoints or invent a final sample beyond the recording.
        if len(times) < 2 or not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
            raise ValueError("Resampling requires increasing timestamps.")
        span = float(times[-1] - times[0])
        n_new = int(np.floor(span * pp.target_fs + 1e-9)) + 1
        if n_new < 2:
            raise ValueError("The chosen rate gives fewer than two samples.")
        t_new = times[0] + np.arange(n_new) / pp.target_fs
        if (pp.target_fs > fs and pp.resample_method != "linear"
                and len(x) > 1 and np.isfinite(x).all() and evenly_spaced(times)):
            x = sinc_interpolate(x, np.interp(t_new, times, np.arange(len(x))))
        else:
            x = np.interp(t_new, times, x)
        times = t_new
        fs    = float(pp.target_fs)

    # Select the actual displayed samples after filtering and resampling.
    # Applying a trim first would create artificial filter edges on every zoom.
    if pp.analysis_start is not None or pp.analysis_end is not None:
        if not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
            raise ValueError("Selected spectra need increasing timestamps.")
        start = 0 if pp.analysis_start is None else int(np.searchsorted(times, pp.analysis_start))
        stop = len(times) if pp.analysis_end is None else int(np.searchsorted(times, pp.analysis_end, side="right"))
        if stop - start < 4:
            raise ValueError("Select at least four processed samples.")
        x, times = x[start:stop].copy(), times[start:stop].copy()
    return x, fs, times


# Preprocessed channels, kept so that switching tabs or channels does not
# re-run the filters. Keyed on _record_key(parsed), which changes when the session is
# re-parsed, plus every preprocessing parameter. Bounded by memory, oldest out.
_PP_CACHE: dict = {}
_PP_CACHE_BYTES = 768 * 2**20


def _record_key(parsed):
    # Object addresses can be reused after a recording is evicted. Hold a
    # distinct token per parse without retaining its entire raw data array.
    return parsed.setdefault("_cache_token", object())


def _pp_key(parsed, time_col, signal_col, fs_manual, pp):
    return (_record_key(parsed), time_col, signal_col, fs_manual,
            tuple(sorted(vars(pp).items())))


def get_preprocessed(
    parsed: dict,
    time_col: int,
    signal_col: int,
    fs_manual: Optional[float],
    pp: PreprocParams,
    *, borrow=False,
) -> tuple[np.ndarray, float, np.ndarray]:
    """Column extraction + preprocessing in one call. Returns (x, fs, times).

    Cached per channel and preprocessing. Copies are returned, so a caller
    that modifies its arrays in place cannot corrupt the cache.
    """
    key = _pp_key(parsed, time_col, signal_col, fs_manual, pp)
    with _STATE_LOCK:
        hit = _PP_CACHE.get(key)
        if hit is not None:
            _PP_CACHE[key] = _PP_CACHE.pop(key)        # most recent last
    if hit is None:
        x, times, fs = get_signal_times_fs(parsed, time_col, signal_col, fs_manual)
        hit = apply_preprocessing(x, fs, times, pp)
        with _STATE_LOCK:
            _PP_CACHE[key] = hit
            total = sum(v[0].nbytes + v[2].nbytes for v in _PP_CACHE.values())
            while total > _PP_CACHE_BYTES and len(_PP_CACHE) > 1:
                old = _PP_CACHE.pop(next(iter(_PP_CACHE)))
                total -= old[0].nbytes + old[2].nbytes
    if borrow:
        return hit  # Internal read-only consumers only.
    x, fs, times = hit
    return x.copy(), fs, times.copy()


# Spectral cubes (DSPkit >= 0.7): the cross-spectral matrix of the selected
# channels, estimated once and shared by PSD, CSD, coherence, the coherence
# matrix, multiple and partial coherence and FDD. Before, each of those ran
# its own Welch, and the matrix ones once per channel pair: on Torroja rec1
# (15 ch x 480,000) FDD took 26 s and the coherence matrix 39 s; a cube takes
# about 1 s to build and every view after that well under a second.
# A request for a subset of a cached cube's channels is served from it.
_CUBE_CACHE: dict = {}
_CUBE_CACHE_SIZE = 6


def get_cube(parsed, session_id, time_col, cols, fs_manual, pp,
             window="hann", nperseg=None, noverlap=None):
    """Return (cube on `cols` in that order, fs, labels). Density scaling."""
    cols = [int(c) for c in cols]
    params = (_record_key(parsed), time_col, fs_manual, tuple(sorted(vars(pp).items())),
              window, nperseg, noverlap)
    if session_id:
        with _STATE_LOCK:
            for (p_, cset), (cube, fs_, ccols) in reversed(list(_CUBE_CACHE.items())):
                if p_ == params and set(cols) <= cset:
                    sub = cube.select([ccols.index(c) for c in cols])
                    return sub, fs_, sub.labels
    data, fs_, _t, labels = get_multichannel(parsed, time_col, cols, fs_manual, pp)
    cube = dsp.spectral_cube(data, fs_, window=window, nperseg=nperseg,
                             noverlap=noverlap, labels=labels)
    if session_id:
        with _STATE_LOCK:
            _CUBE_CACHE[(params, frozenset(cols))] = (cube, fs_, list(cols))
            while len(_CUBE_CACHE) > _CUBE_CACHE_SIZE:
                _CUBE_CACHE.pop(next(iter(_CUBE_CACHE)))
    return cube, fs_, labels


# ─── /api/session ────────────────────────────────────────────────────────────


def _session_summary(sid: str, parsed: dict, time_col: int, fs: Optional[float]) -> dict:
    preview_len = min(50, parsed["n_samples"])
    result = {
        "session_id": sid,
        "column_names": parsed["column_names"],
        "n_columns": parsed["n_columns"],
        "n_samples": parsed["n_samples"],
        "preview": parsed["data"][:, :preview_len].T.tolist(),
    }
    if fs and fs > 0:
        result["fs"] = round(fs, 6)
        result["duration"] = round(parsed["n_samples"] / fs, 4)
    result["time_col"] = time_col
    return result


def _session_response(
    sid: str,
    filename: str,
    detected: Optional[dict],
    orientation: str,
    header_row: int,
    time_col: int,
    fs: Optional[float],
) -> dict:
    """The payload the UI needs to show a loaded file, shared by every entry point."""
    parsed = get_session(sid)["parsed"]

    # fs: the time column wins, then an explicit value, then detection.
    use_fs: Optional[float] = None
    if 0 <= time_col < parsed["n_columns"]:
        t = extract_col(parsed, time_col)
        use_fs = 1.0 / float(np.mean(np.diff(t)))
    elif fs is not None and fs > 0:
        use_fs = float(fs)
    elif detected and detected.get("fs"):
        use_fs = detected["fs"]

    result = _session_summary(sid, parsed, time_col, use_fs)
    result["filename"] = filename
    result["detected"] = detected
    result["orientation"] = orientation
    result["header_row"] = header_row
    return result


@app.post("/api/session/create")
async def session_create(
    file: UploadFile,
    orientation: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    time_col: Optional[int] = Form(None),
    fs: Optional[float] = Form(None),
    source_path: Optional[str] = Form(None),
):
    """
    Upload a file once and start a session.

    With no overrides, layout is auto-detected and echoed back under
    "detected" so the UI can show what it decided. Any field the caller does
    supply wins over detection.
    """
    try:
        raw = await file.read()
        detected = autodetect(raw)

        use_orientation = orientation or detected["orientation"]
        use_header_row  = header_row if header_row is not None else detected["header_row"]
        use_time_col    = time_col   if time_col   is not None else detected["time_col"]

        sid = _new_session(
            raw, file.filename or "data.csv", use_orientation, use_header_row,
            source_path=source_path or None,
        )
        _touch_session(sid, detected=detected)
        return _session_response(
            sid, file.filename or "data.csv", detected,
            use_orientation, use_header_row, use_time_col, fs,
        )
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _require_local_origin(request: Request) -> None:
    """
    Refuse cross-site calls to the endpoints that touch the filesystem.

    The server listens on loopback, but any page in the browser can still POST
    to it. Reading an arbitrary path is the one operation where that matters.

    Two checks, and both are needed:

    * the request must have been addressed to a loopback name. Without this, an
      attacker can point their own domain at 127.0.0.1 (DNS rebinding), at which
      point their Origin and the Host agree and an origin comparison alone
      passes.
    * the Origin, when the browser sends one, must be this server's own.

    Compared against the request's actual host rather than a fixed list, because
    the port is not fixed — the tests run on a random one.
    """
    host = (request.headers.get("host") or "").strip()
    hostname = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    if hostname not in _LOOPBACK_HOSTS:
        raise HTTPException(
            status_code=403,
            detail="Local file access is only available over loopback.",
        )

    origin = request.headers.get("origin")
    if not origin:
        return  # not a browser fetch (curl, the launcher) — no origin to check
    if origin.split("//", 1)[-1] == host or origin in _ALLOWED_ORIGINS:
        return
    raise HTTPException(status_code=403, detail="Cross-site request refused.")


def _find_by_path(source_path: str) -> Optional[str]:
    """The most recent session for this file, if it has been opened before."""
    target = os.path.normcase(os.path.abspath(source_path))
    for meta in _all_meta():
        existing = meta.get("source_path")
        if existing and os.path.normcase(os.path.abspath(existing)) == target:
            return meta["session_id"]
    return None


def _reopen(session_id: str, force_reread: bool = False, touch: bool = True) -> dict:
    """
    Rebuild the response for an existing session, with the state it was left in.

    `force_reread` drops the cached parse so a file edited since it was opened
    comes back with its new contents rather than the copy still in memory.

    `touch` records the session as *opened*, which is what puts it at the top of
    recents and makes it the one restored on next launch. Reading a session to
    compare against is not opening it — the dataset on screen must stay the one
    that comes back — so the comparison path passes False.
    """
    meta = _read_meta(session_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="No such session.")
    if force_reread:
        with _STATE_LOCK:
            _SESSIONS.pop(session_id, None)

    ui = meta.get("ui") or {}
    # Absent is not the same as -1. A blob that never got written — the session
    # was closed inside the 700 ms save debounce — used to reopen with *no* time
    # column, so the time axis came back as a selectable signal and the rate
    # went manual. Fall back to what detection found, exactly as create does.
    # An explicit -1 is a real choice ("this file has no time column") and is
    # still honoured, which is why this tests for None rather than falsiness.
    saved_time_col = ui.get("timeCol")
    detected_meta = meta.get("detected") or {}
    use_time_col = (
        saved_time_col if saved_time_col is not None
        else detected_meta.get("time_col", -1)
    )
    try:
        get_session(session_id)  # rehydrates, raising with a clear reason if it can't
        result = _session_response(
            session_id,
            meta.get("filename", "data.csv"),
            meta.get("detected"),
            meta["orientation"],
            meta["header_row"],
            use_time_col,
            ui.get("fsManual"),
        )
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, IndexError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))

    result["source_path"] = meta.get("source_path")
    result["ui"] = meta.get("ui")
    result["reopened"] = True
    if touch:
        _touch_session(
            session_id,
            source_mtime=_source_mtime(meta.get("source_path")),
            n_columns=result["n_columns"],
            n_samples=result["n_samples"],
        )
    return result


@app.post("/api/session/open")
async def session_open(
    request: Request,
    path: str = Form(...),
    orientation: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    time_col: Optional[int] = Form(None),
    fs: Optional[float] = Form(None),
):
    """
    Start a session from a file already on this machine.

    The upload round-trip is pointless when the data sits next to the app: this
    is what makes a recent-files list and "open DSPkit on this file" possible.

    Opening a path that has been opened before returns *that* session rather
    than a fresh one, so the channels and preprocessing chosen for that record
    come back with it.
    """
    _require_local_origin(request)
    src = Path(path).expanduser()
    if not src.is_file():
        raise HTTPException(status_code=404, detail=f"No file at {src}")

    known = _find_by_path(str(src))
    if known and orientation is None and header_row is None:
        return _reopen(known, force_reread=True)

    try:
        raw = src.read_bytes()
    except OSError as e:
        raise HTTPException(status_code=422, detail=f"Could not read {src}: {e}") from e

    try:
        detected = autodetect(raw)
        use_orientation = orientation or detected["orientation"]
        use_header_row  = header_row if header_row is not None else detected["header_row"]
        use_time_col    = time_col   if time_col   is not None else detected["time_col"]

        sid = _new_session(
            raw, src.name, use_orientation, use_header_row, source_path=str(src),
        )
        _touch_session(sid, detected=detected)
        result = _session_response(
            sid, src.name, detected, use_orientation, use_header_row, use_time_col, fs,
        )
        result["source_path"] = str(src)
        return result
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.get("/api/session/recent")
async def session_recent():
    """
    Files opened before, newest first.

    `available` is false when a path-backed file has moved and no copy was kept,
    so the UI can show it greyed rather than failing on click. `changed` means
    the file on disk has been written since it was opened — worth re-reading.
    """
    items = []
    for meta in _all_meta():
        sid = meta["session_id"]
        source_path = meta.get("source_path")
        on_disk = _source_mtime(source_path)
        items.append({
            "session_id": sid,
            "filename": meta.get("filename"),
            "source_path": source_path,
            "opened_at": meta.get("opened_at"),
            "n_columns": meta.get("n_columns"),
            "n_samples": meta.get("n_samples"),
            "available": bool(on_disk is not None or _data_path(sid).exists()),
            "changed": bool(
                on_disk is not None
                and meta.get("source_mtime") is not None
                and on_disk > meta["source_mtime"]
            ),
        })
    return {"recent": items}


@app.get("/api/session/{session_id}")
async def session_get(session_id: str, touch: bool = True):
    """
    Reopen a session by id, with the UI state it was left in.

    This is the restore path: the frontend remembers only the id, and everything
    else — layout, channels, preprocessing, analysis parameters — comes back
    from here.

    Pass ``touch=false`` to read a session without recording it as opened. That
    is what pinning a dataset for comparison does: it needs the column names and
    the sample rate, but must not displace the dataset on screen as the one this
    app reopens next time.
    """
    return _reopen(session_id, touch=touch)


@app.put("/api/session/{session_id}/state")
async def session_save_state(session_id: str, request: Request):
    """
    Store the UI state for a session.

    Kept per file rather than globally: the channels and cutoffs that suit one
    record are usually wrong for the next, so restoring them by file is the only
    version that is actually useful.
    """
    if _read_meta(session_id) is None:
        raise HTTPException(status_code=404, detail="No such session.")
    try:
        ui = await request.json()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"Invalid JSON: {e}") from e
    if not isinstance(ui, dict):
        raise HTTPException(status_code=422, detail="Expected a JSON object.")
    _touch_session(session_id, ui=ui)
    return {"ok": True}


@app.post("/api/session/reparse")
async def session_reparse(
    session_id: str = Form(...),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    fs: Optional[float] = Form(None),
):
    """Re-read a session's file with a different layout, without re-uploading."""
    try:
        sess = get_session(session_id)
        parsed = parse_file(sess["raw"], orientation, header_row)
        with _STATE_LOCK:
            sess["parsed"] = parsed
            sess["orientation"] = orientation
            sess["header_row"] = header_row
        # Remember the corrected layout, so reopening doesn't re-guess wrongly.
        _touch_session(
            session_id,
            orientation=orientation,
            header_row=header_row,
            n_columns=parsed["n_columns"],
            n_samples=parsed["n_samples"],
        )

        use_fs: Optional[float] = None
        if 0 <= time_col < parsed["n_columns"]:
            t = extract_col(parsed, time_col)
            use_fs = 1.0 / float(np.mean(np.diff(t)))
        elif fs is not None and fs > 0:
            use_fs = float(fs)

        result = _session_summary(session_id, parsed, time_col, use_fs)
        result["orientation"] = orientation
        result["header_row"] = header_row
        return result
    except (ValueError, TypeError, KeyError, IndexError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.delete("/api/session/{session_id}")
async def session_delete(session_id: str):
    _forget_session(session_id)
    return {"ok": True}


# ─── /api/signal/parse ───────────────────────────────────────────────────────


@app.post("/api/signal/parse")
def signal_parse(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    fs: Optional[float] = Form(None),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        preview_len = min(50, parsed["n_samples"])
        preview = parsed["data"][:, :preview_len].T.tolist()
        result = {
            "column_names": parsed["column_names"],
            "n_columns": parsed["n_columns"],
            "n_samples": parsed["n_samples"],
            "preview": preview,
        }
        inferred_fs: Optional[float] = None
        if time_col >= 0 and time_col < parsed["n_columns"]:
            t = extract_col(parsed, time_col)
            inferred_fs = 1.0 / float(np.mean(np.diff(t)))
        elif fs is not None and fs > 0:
            inferred_fs = float(fs)
        if inferred_fs:
            result["fs"] = round(inferred_fs, 6)
            result["duration"] = round(parsed["n_samples"] / inferred_fs, 4)
        return result
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── /api/signal/info ────────────────────────────────────────────────────────


@app.post("/api/signal/info")
def signal_info(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cols = [int(c.strip()) for c in signal_cols.split(",") if c.strip()]
        inferred_fs: Optional[float] = fs
        if time_col >= 0:
            t = extract_col(parsed, time_col)
            inferred_fs = 1.0 / float(np.mean(np.diff(t)))
        signals_info = []
        for col in cols:
            x = extract_col(parsed, col)
            signals_info.append({
                "name": parsed["column_names"][col],
                "rms": float(dsp.rms(x)),
                "peak": float(dsp.peak(x)),
                "crest_factor": float(dsp.crest_factor(x)),
            })
        n_samples = parsed["n_samples"]
        duration = n_samples / inferred_fs if inferred_fs else None
        return {"n_samples": n_samples, "fs": inferred_fs, "duration": duration, "signals": signals_info}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/signal/timing")
def signal_timing(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    pp: PreprocParams = Depends(),
):
    """Whether the record to be resampled (after the trim) is evenly spaced."""
    try:
        if time_col < 0:        # a typed rate defines an even grid
            return {"evenly_spaced": True}
        times = extract_col(resolve_parsed(file, session_id, orientation, header_row), time_col)
        if pp.win_start is not None or pp.win_end is not None:
            i0, i1 = trim_range(pp, 1.0 / float(np.mean(np.diff(times))), len(times))
            times = times[i0:i1]
        return {"evenly_spaced": evenly_spaced(times)}
    except ValueError as e:
        raise HTTPException(400, str(e))


# ─── /api/signal/timeseries ──────────────────────────────────────────────────


@app.post("/api/signal/timeseries")
def signal_timeseries(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),   # JSON array e.g. "[0, 1, 2]"
    fs: Optional[float] = Form(None),
    max_points: int = Form(DEFAULT_MAX_POINTS),
    include_raw: bool = Form(True),
    view_start: Optional[float] = Form(None),   # seconds, on the plotted axis
    view_end: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    The plotted record: processed, and optionally the original behind it.

    Three things keep this from shipping the whole file:

    ``max_points`` thins to what a chart can draw, keeping the min and max of
    each bin so nothing is deleted between kept samples. ``view_start`` and
    ``view_end`` restrict that budget to the visible window, so zooming buys
    real resolution instead of magnifying a thinned curve. ``include_raw``
    drops the untouched copy that is drawn as a ghost behind the processed
    trace — which is 91% of the response once the record has been resampled
    down, the case where the user has explicitly asked for less data.
    """
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)

        # Reference time axis from first column
        x0, t_raw, fs_raw = get_signal_times_fs(parsed, time_col, cols[0], fs)
        if t_raw is None:
            t_raw = np.arange(len(x0)) / fs_raw

        trimmed = pp.win_start is not None or pp.win_end is not None
        # Steps that change the values, as opposed to the trim, which only
        # selects them. The ghost "original" trace is only worth sending when
        # one of these is on: after a trim alone it would sit exactly under
        # the processed trace.
        changes_values = any(v is not None for v in [
            pp.detrend_order, pp.hp_cutoff, pp.lp_cutoff, pp.notch_freq, pp.target_fs,
        ]) or bool(pp.calculus_order) or any(
            getattr(pp, k + "_mode") == "target" and filter_step_on(pp, k) for k in ("hp", "lp"))
        preprocessed = trimmed or changes_values
        want_raw = bool(include_raw) and changes_values
        process = preprocessed or pp.analysis_start is not None or pp.analysis_end is not None
        if process:
            x0_proc, fs_proc, t_proc = get_preprocessed(parsed, time_col, cols[0], fs, pp, borrow=True)
        else:
            x0_proc, fs_proc, t_proc = x0, fs_raw, t_raw

        # The original is "before filtering", not "before trimming": cut to the
        # same span as the processed record. Sent whole, it stretched the time
        # axis back to the full record (Torroja trimmed to 0-500 s still showed
        # 0-4800 s), so the trim looked as if it had not been applied.
        if trimmed and len(t_proc):
            keep = (t_raw >= t_proc[0]) & (t_raw <= t_proc[-1])
        else:
            keep = slice(None)
        t_raw_c = t_raw[keep]

        raw_series, proc_series, names = [], [], []
        for i, col in enumerate(cols):
            if i == 0:
                x_proc = x0_proc
            elif process:
                x_proc, _, _ = get_preprocessed(parsed, time_col, col, fs, pp, borrow=True)
            else:
                x_proc = extract_col(parsed, col)
            names.append(parsed["column_names"][col])
            proc_series.append(x_proc)
            if want_raw:
                raw_series.append(extract_col(parsed, col)[keep])

        n_total = len(t_proc)

        # The visible window, applied before thinning so the budget is spent on
        # what is on screen. Both axes are cut to the same span in seconds; they
        # have different sample counts once the record has been resampled.
        def window(t, series):
            return _view_window(t, series, view_start, view_end)

        t_proc_v, proc_v = window(t_proc, proc_series)
        t_proc_d, proc_d, dec_proc = decimate_xy(t_proc_v, proc_v, max_points)

        result = {
            "times_proc": to_list(t_proc_d),
            "fs_raw":     fs_raw,
            "fs_proc":    fs_proc,
            "n_proc":     n_total,
            "n_total":    n_total,
            "preprocessed": preprocessed,
            "decimated":  bool(dec_proc),
            "view":       None if view_start is None and view_end is None
                          else [view_start, view_end],
        }

        # Translate the visible time interval to a half-open source slice.
        # Neither the padded display window nor the resampled grid is suitable.
        if view_start is not None and view_end is not None and len(t_proc):
            lo = max(view_start, t_proc[0])
            hi = min(view_end, t_proc[-1])
            if lo <= hi and np.all(t_raw[1:] > t_raw[:-1]):
                result["view_samples"] = [int(np.searchsorted(t_raw, lo)),
                                          int(np.searchsorted(t_raw, hi, side="right"))]

        if want_raw:
            t_raw_v, raw_v = window(t_raw_c, raw_series)
            t_raw_d, raw_d, dec_raw = decimate_xy(t_raw_v, raw_v, max_points)
            result["times_raw"] = to_list(t_raw_d)
            result["decimated"] = bool(dec_proc or dec_raw)
            result["signals"] = [
                {"name": names[i],
                 "signal_raw": to_list(raw_d[i]),
                 "signal_proc": to_list(proc_d[i])}
                for i in range(len(cols))
            ]
        else:
            # No ghost trace: either it was switched off, or there is no
            # preprocessing and so nothing for it to differ from. The plotted
            # trace goes once, under the processed names. Filling the raw names
            # with the same series used to send every number twice -- half of
            # a 12 MB response on a six-channel record.
            result["times_raw"] = None
            result["signals"] = [
                {"name": names[i], "signal_raw": None,
                 "signal_proc": to_list(proc_d[i])}
                for i in range(len(cols))
            ]
        # Arrays were already converted by to_list. Avoid walking every sample
        # again in FastAPI's generic JSON encoder.
        return SafeJSONResponse(result)
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── spectral ────────────────────────────────────────────────────────────────


_FFT_CACHE: dict = {}
_ACF_CACHE: dict = {}
_FFT_CACHE_SIZE = 4
# warnings.catch_warnings swaps process-global filters; two threads inside it
# at once can leave a filter installed or record each other's warnings.
_WARNINGS_LOCK = threading.Lock()


def _real_fft(x, fs, window, scaling):
    """Amplitude and complex bins for all GUI consumers of a real FFT."""
    n = len(x)
    win = get_window(window or "boxcar", n) if window != "none" else np.ones(n)
    spectrum = np.fft.rfft(x * win)
    amp = np.abs(spectrum) / win.sum()
    # Only bins with a negative-frequency partner get scaled.
    amp[1:(n + 1) // 2] *= np.sqrt(2.0) if scaling == "rms" else 2.0
    return np.fft.rfftfreq(n, d=1.0 / fs), amp, spectrum


def _fft_spectra(parsed, cols, time_col, fs, pp, window, scaling):
    """Amplitude and phase spectra, one FFT per channel."""
    names, amps, phases = [], [], []
    freqs = None
    for col in cols:
        x, fs_, _ = get_preprocessed(parsed, time_col, col, fs, pp)
        freqs, amp, X = _real_fft(x, fs_, window, scaling)
        names.append(parsed["column_names"][col])
        amps.append(amp)
        phases.append(np.angle(X, deg=True))
    return freqs, names, amps, phases


@app.post("/api/spectral/fft")
def spectral_fft(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    scaling: str = Form("amplitude"),
    max_points: int = Form(DEFAULT_MAX_POINTS),
    view_start: Optional[float] = Form(None),   # Hz, the visible window
    view_end: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    """Amplitude and phase spectra of whole records.

    ``view_start`` and ``view_end`` restrict the point budget to the visible
    band, so zooming shows the real bin spacing (1 / duration) instead of the
    thinned overview.
    """
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        # A zoom asks for the same spectra again with only the window changed,
        # so they are kept for the session: recomputing meant one or two full
        # FFTs per channel per zoom, which on a long record of awkward length
        # (KW51: 247,742 samples) was ~2 s for six channels.
        if scaling not in ("amplitude", "rms"):
            raise ValueError(f"{scaling!r} is not an FFT scaling; use 'amplitude' or 'rms'.")
        # _record_key(parsed) changes when the session is re-parsed with a new layout.
        key = (session_id, _record_key(parsed), orientation, header_row, tuple(cols),
               time_col, fs, window, scaling,
               tuple(sorted(vars(pp).items()))) if session_id else None
        with _STATE_LOCK:
            hit = _FFT_CACHE.get(key) if key else None
        if hit is None:
            hit = _fft_spectra(parsed, cols, time_col, fs, pp, window, scaling)
            if key:
                with _STATE_LOCK:
                    _FFT_CACHE[key] = hit
                    while len(_FFT_CACHE) > _FFT_CACHE_SIZE:
                        _FFT_CACHE.pop(next(iter(_FFT_CACHE)))
        freqs, names, amps, phases = hit

        # A full-length FFT has one bin per two samples, far more than a chart
        # can draw. Thin here so the bins are never serialised, with only the
        # amplitudes choosing which bins survive.
        n_amp = len(amps)
        f_v, series = _view_window(freqs, amps + phases, view_start, view_end)
        f_d, series, decimated = decimate_xy(
            f_v, series, max_points, drivers=list(range(n_amp)))
        return {
            "freqs": to_list(f_d),
            "n_bins": len(freqs),
            "df": float(freqs[1] - freqs[0]) if len(freqs) > 1 else None,
            "decimated": bool(decimated),
            "view": None if view_start is None and view_end is None
                    else [view_start, view_end],
            "signals": [{"name": names[i],
                         "amplitude": to_list(series[i]),
                         "phase": to_list(series[n_amp + i])}
                        for i in range(n_amp)],
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/spectral/psd")
def spectral_psd(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    noverlap: Optional[int] = Form(None),
    scaling: str = Form("density"),
    method: str = Form("welch"),          # "welch" | "ar"
    ar_order: int = Form(0),               # 0 = choose automatically
    ar_method: str = Form("burg"),
    ar_criterion: str = Form("aic"),
    n_freqs: int = Form(2048),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x0, fs_, _ = get_preprocessed(parsed, time_col, cols[0], fs, pp)

        if method == "ar":
            # An all-pole fit rather than averaged periodograms. It resolves
            # what Welch cannot on a short record, and it is a model: the order
            # decides what the spectrum says, so it is echoed back per channel.
            signals, orders = [], []
            for col in cols:
                x, _, _ = get_preprocessed(parsed, time_col, col, fs, pp)
                f_ar, pxx, info = dsp.ar_psd(
                    x, fs_, order=(ar_order if ar_order and ar_order > 0 else None),
                    method=ar_method, criterion=ar_criterion, n_freqs=n_freqs)
                signals.append({"name": parsed["column_names"][col],
                                "Pxx": to_list(pxx), "order": info["order"],
                                "stable": info["reflection_stable"]})
                orders.append(info["order"])
            return {"freqs": to_list(f_ar), "signals": signals, "method": "ar",
                    "ar_method": ar_method,
                    "ar_orders": orders,
                    "ar_selected": ar_criterion if not ar_order else None}

        if scaling not in ("density", "spectrum"):
            raise ValueError(f"{scaling!r} is not a PSD scaling; use 'density' or 'spectrum'.")
        cube, _, _ = get_cube(parsed, session_id, time_col, cols, fs, pp,
                              window=window, nperseg=nperseg, noverlap=noverlap)
        P = cube.psd()
        if scaling == "spectrum":
            # density -> power spectrum: they differ only by the window's
            # equivalent noise bandwidth, so one cube serves both.
            w = get_window(window, cube.nperseg)
            P = P * (cube.fs * np.sum(w ** 2) / np.sum(w) ** 2)
        signals = [{"name": parsed["column_names"][col], "Pxx": to_list(P[i])}
                   for i, col in enumerate(cols)]
        return {"freqs": to_list(cube.freqs), "signals": signals, "method": "welch"}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/spectral/segment_advice")
def spectral_segment_advice(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    nperseg: Optional[int] = Form(None),
    noverlap: Optional[int] = Form(None),
    window: str = Form("hann"),
    n_inputs: int = Form(1),
    target_segments: int = Form(20),
    pp: PreprocParams = Depends(),
):
    """
    Whether this nperseg resolves the peaks and still averages enough.

    Answers the question every Welch parameter poses, in both directions at
    once. Runs on the first selected channel — the trade is set by the sharpest
    resonance in the record, and looking at one channel is enough to find it.
    """
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, _ = get_preprocessed(parsed, time_col, cols[0], fs, pp)
        r = dsp.segment_advice(
            x, fs_, nperseg=nperseg, noverlap=noverlap, window=window,
            n_inputs=n_inputs, target_segments=target_segments)
        r["channel"] = parsed["column_names"][cols[0]]
        r.pop("scores", None)
        return r
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/spectral/autocorrelation")
def spectral_autocorrelation(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    normalize: bool = Form(True),
    max_lag: Optional[float] = Form(None),
    lag_windows: str = Form("[]"),        # JSON list of lag-window names
    bt_max_lag: Optional[float] = Form(None),
    bt_lag_unit: str = Form("samples"),   # "samples" | "seconds"
    bt_decay: float = Form(3.0),
    max_points: int = Form(DEFAULT_MAX_POINTS),
    view_start: Optional[float] = Form(None),   # the visible window, x-axis units
    view_end: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        # Kept per session like the FFT: a zoom only changes the window, and
        # each ACF is a 2N-point transform pair (~0.5 s per channel on KW51).
        key = (session_id, _record_key(parsed), orientation, header_row, tuple(cols),
               time_col, fs, normalize, max_lag,
               tuple(sorted(vars(pp).items()))) if session_id else None
        with _STATE_LOCK:
            hit = _ACF_CACHE.get(key) if key else None
        if hit is None:
            names, acfs, lags, fs_ = [], [], None, None
            for col in cols:
                x, fs_, _ = get_preprocessed(parsed, time_col, col, fs, pp)
                lags, acf = dsp.autocorrelation(x, fs=fs_, normalize=normalize, max_lag=max_lag)
                names.append(parsed["column_names"][col])
                acfs.append(acf)
            hit = (lags, names, acfs, fs_)
            if key:
                with _STATE_LOCK:
                    _ACF_CACHE[key] = hit
                    while len(_ACF_CACHE) > _FFT_CACHE_SIZE:
                        _ACF_CACHE.pop(next(iter(_ACF_CACHE)))
        lags, names, acfs, fs_ = hit
        # One lag per sample without a cap, which is the same O(N) payload the
        # time series had. Thinning keeps the extremes, so a sharp peak at a
        # periodicity still lands on the chart.
        lags_v, acfs_v = _view_window(lags, acfs, view_start, view_end)
        lags_d, acfs_d, acf_decimated = decimate_xy(lags_v, acfs_v, max_points)
        signals = [{"name": names[i], "acf": to_list(acfs_d[i])}
                   for i in range(len(names))]

        # Blackman-Tukey: the spectrum as the transform of the autocorrelation,
        # one curve per lag window, against Welch on the same channel as the
        # reference. The comparison is the point -- a lag window trades
        # resolution for variance, and you can see which you bought.
        bt = None
        wins = [str(w) for w in json.loads(lag_windows)]
        if wins:
            # The lag count can be given either way. Seconds is usually the
            # natural unit -- it is what sets the frequency resolution, roughly
            # 1/(max lag in seconds) -- while samples is what the estimator
            # actually consumes.
            bt_lags = None
            if bt_max_lag:
                bt_lags = (int(round(float(bt_max_lag) * fs_))
                           if bt_lag_unit == "seconds" else int(bt_max_lag))
                if bt_lags < 4:
                    raise ValueError(
                        "That is {} lag(s) at {:g} Hz — too few to estimate a "
                        "spectrum from. Ask for at least {:.4g} s.".format(
                            bt_lags, fs_, 4 / fs_)
                    )
            x, _, _ = get_preprocessed(parsed, time_col, cols[0], fs, pp)
            f_ref, p_ref = dsp.psd(x, fs=fs_)
            curves = []
            for w in wins:
                try:
                    f, p, neg = dsp.blackman_tukey_psd(
                        x, fs_, lag_window_name=w,
                        max_lag=bt_lags, decay=float(bt_decay))
                except ValueError as e:
                    curves.append({"window": w, "error": str(e)})
                    continue
                # The window itself and what it does to the ACF, so the taper
                # is visible rather than an invisible step between two plots.
                m = bt_lags if bt_lags else max(8, len(x) // 10)
                m = max(4, min(m, len(x) - 1))
                win = dsp.lag_window(w, m, decay=float(bt_decay))
                # Biased ACF of the demeaned record, first m lags. Through the
                # FFT: np.correlate(mode="full") is O(N^2), minutes on a long
                # record, and gives the same sum(x[n] x[n+k]) / N.
                acf_raw = dsp.autocorrelation(x - x.mean(), normalize=False)[1][:m]
                scale = np.max(np.abs(acf_raw)) or 1.0
                curves.append({
                    "window": w,
                    "freqs": to_list(f),
                    "psd": to_list(p),
                    "negative_fraction": neg,
                    "safe": w in dsp.NONNEGATIVE_LAG_WINDOWS,
                    "taper_lags": to_list(np.arange(m) / fs_),
                    "taper": to_list(win),
                    "acf_raw": to_list(acf_raw / scale),
                    "acf_tapered": to_list(acf_raw * win / scale),
                })
            bt = {
                "name": parsed["column_names"][cols[0]],
                "reference": {"freqs": to_list(f_ref), "psd": to_list(p_ref)},
                "curves": curves,
                "max_lag": bt_lags,
                "max_lag_s": (bt_lags / fs_) if bt_lags else None,
            }

        # Echoed because it decides the y-axis units: a normalized ACF is a
        # dimensionless ratio, an unnormalized one is in the signal's unit squared.
        return {"lags": to_list(lags_d), "signals": signals, "normalized": normalize,
                "n_lags": len(lags), "decimated": bool(acf_decimated),
                "view": None if view_start is None and view_end is None
                        else [view_start, view_end],
                "blackman_tukey": bt}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/spectral/cross_correlation")
def spectral_cross_correlation(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col_x: int = Form(...),
    signal_col_y: int = Form(...),
    fs: Optional[float] = Form(None),
    normalize: bool = Form(True),
    max_lag: Optional[float] = Form(None),
    max_points: int = Form(DEFAULT_MAX_POINTS),
    view_start: Optional[float] = Form(None),   # lag window, seconds
    view_end: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col_x, fs, pp)
        y, _, _ = get_preprocessed(parsed, time_col, signal_col_y, fs, pp)
        lags, ccf = dsp.cross_correlation(x, y, fs=fs_, normalize=normalize, max_lag=max_lag)
        # See the ACF endpoint: this decides whether the axis carries a unit.
        # The channel names travel with the result so the chart can say which one
        # leads. CCF[k] = sum x[n]*y[n+k], so a peak at k > 0 means y is the
        # delayed copy and x leads. That convention is easy to state backwards --
        # dspkit's own docstring had it inverted until 2026-09-02 -- so the app
        # spells the direction out rather than leaving it to be inferred.
        # 2N - 1 lags uncapped (495k on a KW51 record, ~10 MB of JSON):
        # thinned like the ACF, and a zoom re-fetches the lag window.
        n_lags = len(lags)
        lags_v, (ccf_v,) = _view_window(lags, [ccf], view_start, view_end)
        lags, (ccf,), dec = decimate_xy(lags_v, [ccf_v], max_points)
        return {"lags": to_list(lags), "ccf": to_list(ccf), "normalized": normalize,
                "n_lags": n_lags, "decimated": bool(dec),
                "view": None if view_start is None and view_end is None
                        else [view_start, view_end],
                "x_label": parsed["column_names"][signal_col_x],
                "y_label": parsed["column_names"][signal_col_y]}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


def _pair(i: int, j: int) -> list[int]:
    """Channels for a two-signal cube; one channel when x and y are the same."""
    return [int(i)] if int(i) == int(j) else [int(i), int(j)]


@app.post("/api/spectral/csd")
def spectral_csd(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col_x: int = Form(...),
    signal_col_y: int = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    noverlap: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cube, _, _ = get_cube(parsed, session_id, time_col,
                              _pair(signal_col_x, signal_col_y), fs, pp,
                              window=window, nperseg=nperseg, noverlap=noverlap)
        freqs, Pxy = cube.freqs, cube.csd(0, -1)
        return {"freqs": to_list(freqs), "magnitude": to_list(np.abs(Pxy)), "phase_deg": to_list(np.angle(Pxy, deg=True))}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/spectral/coherence")
def spectral_coherence(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col_x: int = Form(...),
    signal_col_y: int = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    noverlap: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cube, _, _ = get_cube(parsed, session_id, time_col,
                              _pair(signal_col_x, signal_col_y), fs, pp,
                              window=window, nperseg=nperseg, noverlap=noverlap)
        freqs, Cxy, Pxy = cube.freqs, cube.coherence(0, -1), cube.csd(0, -1)
        return {"freqs": to_list(freqs), "Cxy": to_list(Cxy), "phase_deg": to_list(np.angle(Pxy, deg=True))}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── filter ──────────────────────────────────────────────────────────────────


@app.post("/api/filter/apply")
def filter_apply(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    filter_type: str = Form(...),
    cutoff: Optional[float] = Form(None),
    low: Optional[float] = Form(None),
    high: Optional[float] = Form(None),
    freq: Optional[float] = Form(None),
    order: int = Form(4),
    zero_phase: bool = Form(True),
    max_points: int = Form(DEFAULT_MAX_POINTS),
    view_start: Optional[float] = Form(None),   # the visible window, x-axis units
    view_end: Optional[float] = Form(None),
    design: str = Form("cutoff"),               # "cutoff" | "target"
    pass_edge: Optional[float] = Form(None),
    pass_edge2: Optional[float] = Form(None),
    stop_edge: Optional[float] = Form(None),
    stop_edge2: Optional[float] = Form(None),
    pass_loss: float = Form(1.0),
    stop_atten: float = Form(60.0),
    family: str = Form("butter"),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)

        ft = filter_type.lower()
        designed = None
        if design == "target" and ft != "notch":
            designed = dsp.design_filter(
                ft, fs_, _edge_pair(pass_edge, pass_edge2), _edge_pair(stop_edge, stop_edge2),
                pass_loss, stop_atten, family, zero_phase)
            y = designed.apply(x)
        elif ft == "lowpass":
            if cutoff is None: raise ValueError("A low-pass filter needs a cutoff frequency.")
            y = dsp.lowpass(x, fs_, cutoff, order=order, zero_phase=zero_phase)
        elif ft == "highpass":
            if cutoff is None: raise ValueError("A high-pass filter needs a cutoff frequency.")
            y = dsp.highpass(x, fs_, cutoff, order=order, zero_phase=zero_phase)
        elif ft == "bandpass":
            if low is None or high is None: raise ValueError("A band-pass filter needs both a lower and an upper cutoff frequency.")
            y = dsp.bandpass(x, fs_, low, high, order=order, zero_phase=zero_phase)
        elif ft == "bandstop":
            if low is None or high is None: raise ValueError("A band-stop filter needs both a lower and an upper cutoff frequency.")
            y = dsp.bandstop(x, fs_, low, high, order=order, zero_phase=zero_phase)
        elif ft == "notch":
            if freq is None: raise ValueError("A notch filter needs the frequency to remove.")
            y = dsp.notch(x, fs_, freq, zero_phase=zero_phase)
        else:
            raise ValueError(f"{filter_type!r} is not a filter type this app knows.")

        # Filtered over the whole record, then cut: filtering only the window
        # would add edge transients that are not in the real result.
        t_v, xy_v = _view_window(t, [x, y], view_start, view_end)
        t_d, (x_d, y_d), dec = decimate_xy(t_v, xy_v, max_points)
        return {"times": to_list(t_d), "signal_raw": to_list(x_d),
                "signal_filtered": to_list(y_d),
                "n_total": len(t), "decimated": bool(dec),
                "view": None if view_start is None and view_end is None else [view_start, view_end],
                **({"design": design_summary(designed)} if designed else {}),}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


def _edge_pair(first: Optional[float], second: Optional[float]) -> list:
    """The edges that were given; design_filter says if the count is wrong."""
    return [v for v in (first, second) if v is not None]


@app.post("/api/filter/design")
def filter_design(
    fs: float = Form(...),
    kind: str = Form(...),
    pass_edge: Optional[float] = Form(None),
    pass_edge2: Optional[float] = Form(None),
    stop_edge: Optional[float] = Form(None),
    stop_edge2: Optional[float] = Form(None),
    pass_loss: float = Form(1.0),
    stop_atten: float = Form(60.0),
    family: str = Form("butter"),
    zero_phase: bool = Form(True),
    n_points: int = Form(1024),
):
    """Design a filter from an attenuation target and return its total response."""
    try:
        d = dsp.design_filter(kind, fs, _edge_pair(pass_edge, pass_edge2),
                              _edge_pair(stop_edge, stop_edge2), pass_loss, stop_atten,
                              family, zero_phase)
        nyq = d.fs / 2.0
        grid = np.linspace(0.0, nyq, max(16, min(n_points, 8192)))
        # The edges themselves are on the curve, so a narrow transition is
        # never drawn as if it missed them.
        freqs = np.union1d(grid, np.array(d.passband + d.stopband))
        return {**design_summary(d), "freqs": to_list(freqs),
                "response_db": to_list(d.response_db(freqs))}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/filter/response")
async def filter_response(
    fs: float = Form(...),
    hp_cutoff: Optional[float] = Form(None),
    hp_order: int = Form(4),
    lp_cutoff: Optional[float] = Form(None),
    lp_order: int = Form(4),
    notch_freq: Optional[float] = Form(None),
    notch_q: float = Form(30.0),
    zero_phase: bool = Form(True),
    n_points: int = Form(512),
    hp_mode: str = Form("cutoff"),
    hp_pass: Optional[float] = Form(None),
    hp_stop: Optional[float] = Form(None),
    hp_loss: float = Form(1.0),
    hp_atten: float = Form(60.0),
    hp_family: str = Form("butter"),
    lp_mode: str = Form("cutoff"),
    lp_pass: Optional[float] = Form(None),
    lp_stop: Optional[float] = Form(None),
    lp_loss: float = Form(1.0),
    lp_atten: float = Form(60.0),
    lp_family: str = Form("butter"),
):
    """
    Magnitude response of the preprocessing filter chain, for overlaying on a
    spectrum.

    Designed with the same scipy calls dspkit uses, so the curve is the filter
    that actually runs rather than an idealised one. Zero-phase filtering
    applies the filter forwards and backwards, so the magnitude response is
    squared -- which moves the real -3 dB point well inside the nominal cutoff.
    That discrepancy is the main reason to draw this at all.
    """
    try:
        from scipy import signal as _sig

        if fs <= 0:
            raise ValueError("The sample rate has to be greater than zero.")
        nyq = fs / 2.0
        w = np.linspace(0.0, nyq, max(16, min(n_points, 8192)))
        mag = np.ones_like(w)
        stages = []

        orders = {"hp": hp_order, "lp": lp_order}
        for step, kind, mode, cutoff, order, edges, rest in (
            ("hp", "highpass", hp_mode, hp_cutoff, hp_order, (hp_pass, hp_stop), (hp_loss, hp_atten, hp_family)),
            ("lp", "lowpass", lp_mode, lp_cutoff, lp_order, (lp_pass, lp_stop), (lp_loss, lp_atten, lp_family)),
        ):
            if mode == "target":
                if edges[0] is None or edges[1] is None:
                    continue
                d = dsp.design_filter(kind, fs, *edges, *rest, zero_phase)
                stages.append(d.sos)
                orders[step] = d.order
            elif cutoff is not None and 0 < cutoff < nyq:
                stages.append(_sig.butter(order, cutoff, btype=kind, fs=fs, output="sos"))
        for sos in stages:
            _, h = _sig.sosfreqz(sos, worN=w, fs=fs)
            mag *= np.abs(h)

        if notch_freq is not None and 0 < notch_freq < nyq:
            b, a = _sig.iirnotch(notch_freq, notch_q, fs=fs)
            _, h = _sig.freqz(b, a, worN=w, fs=fs)
            mag *= np.abs(h)

        applied = bool(stages) or (notch_freq is not None and 0 < notch_freq < nyq)
        if zero_phase:
            mag = mag ** 2          # filtfilt: forward + reverse

        # Where the response actually crosses -3 dB, which is what you read off.
        half_power = float(1 / np.sqrt(2))
        crossings = []
        for i in range(1, len(w)):
            a0, b0 = mag[i - 1], mag[i]
            if (a0 - half_power) * (b0 - half_power) < 0:
                frac = (half_power - a0) / (b0 - a0) if b0 != a0 else 0.0
                crossings.append(float(w[i - 1] + frac * (w[i] - w[i - 1])))

        return {
            "freqs": to_list(w),
            "magnitude": to_list(mag),
            "applied": applied,
            "zero_phase": zero_phase,
            "minus3db": crossings[:4],
            "effective_order": {
                "hp": orders["hp"] * (2 if zero_phase else 1),
                "lp": orders["lp"] * (2 if zero_phase else 1),
            },
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── time-frequency ───────────────────────────────────────────────────────────

def _absolute_times(times, t):
    """
    Put a transform's time axis on the same clock as the signal it came from.

    scipy and dspkit both build a transform's time axis from zero, while
    `get_preprocessed` returns the record's own timestamps. Those disagree
    whenever a preprocessing window is set, or whenever the file's time column
    simply does not start at zero — the STFT would say 0-2 s for a window the
    time-series tab labels 9-11 s.

    Nothing noticed while each lived in its own tab. The Explorer puts them on
    one shared axis, where the disagreement makes the layout meaningless, so
    the offset is applied here for every surface rather than patched in the one
    caller that happened to reveal it.
    """
    times = np.asarray(times, dtype=float)
    if t is None or len(t) == 0 or times.size == 0:
        return times
    return times + float(t[0])


def _decimate_surface(freqs, times, Z, max_freq=None, max_time=None):
    """
    Thin a time-frequency surface for display, keeping the peaks.

    A capped WVD is still 1025 x 2048 values, which is ~48 MB of JSON and more
    cells than there are pixels to draw them in. Decimating is not a loss of
    information at that point; it is declining to send information the screen
    cannot show.

    Plain striding would be wrong here, though: a ridge one bin wide is exactly
    what you are looking for on these surfaces, and striding drops it whenever
    it falls between samples. Each output cell is therefore the *most extreme*
    input value in its block, sign preserved -- the same reasoning behind
    min/max decimation of a waveform. WVD and SPWVD go negative, so taking the
    largest magnitude rather than the largest value is what keeps a strong
    negative interference term visible.

    Returns (freqs, times, Z) unchanged when no cap applies.
    """
    Z = np.asarray(Z)
    if Z.ndim != 2:
        return freqs, times, Z
    n_f, n_t = Z.shape
    rs = 1 if not max_freq or max_freq <= 0 else max(1, -(-n_f // int(max_freq)))
    cs = 1 if not max_time or max_time <= 0 else max(1, -(-n_t // int(max_time)))
    if rs == 1 and cs == 1:
        return freqs, times, Z

    # Trim to whole blocks. The remainder is at most one block on each axis,
    # which is below the resolution the result is being reduced to anyway.
    n_f2, n_t2 = (n_f // rs) * rs, (n_t // cs) * cs
    if n_f2 == 0 or n_t2 == 0:
        return freqs, times, Z
    blocks = (Z[:n_f2, :n_t2]
              .reshape(n_f2 // rs, rs, n_t2 // cs, cs)
              .transpose(0, 2, 1, 3)
              .reshape(n_f2 // rs, n_t2 // cs, rs * cs))
    idx = np.abs(blocks).argmax(axis=2)
    out = np.take_along_axis(blocks, idx[:, :, None], axis=2)[:, :, 0]

    # The axes must name the cells that survived, so a click still maps back to
    # a real time and frequency. The block's first sample is that label.
    f_out = np.asarray(freqs)[:n_f2:rs]
    t_out = np.asarray(times)[:n_t2:cs]
    return f_out, t_out, out




@app.post("/api/timefreq/stft")
def timefreq_stft(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(256),
    noverlap: Optional[int] = Form(None),
    max_freq: Optional[int] = Form(None),
    max_time: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        freqs, times, Zxx = dsp.stft(x, fs_, window=window, nperseg=nperseg, noverlap=noverlap)
        times = _absolute_times(times, t)
        freqs, times, M = _decimate_surface(freqs, times, np.abs(Zxx), max_freq, max_time)
        return {"freqs": to_list(freqs), "times": to_list(times), "magnitude": to_list(M)}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/timefreq/fsst")
def timefreq_fsst(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(256),
    noverlap: Optional[int] = Form(None),
    threshold: float = Form(1e-3),
    max_freq: Optional[int] = Form(None),
    max_time: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    """Synchrosqueezed STFT — the same window, with the smear removed."""
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        freqs, times, Tx = dsp.synchrosqueeze_stft(
            x, fs_, window=window, nperseg=nperseg,
            noverlap=noverlap, threshold=threshold,
        )
        times = _absolute_times(times, t)
        freqs, times, M = _decimate_surface(freqs, times, np.abs(Tx), max_freq, max_time)
        return {"freqs": to_list(freqs), "times": to_list(times), "magnitude": to_list(M)}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/timefreq/cwt")
def timefreq_cwt(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    f_min: float = Form(1.0),
    f_max: Optional[float] = Form(None),
    n_freqs: int = Form(50),
    w: float = Form(6.0),
    max_freq: Optional[int] = Form(None),
    max_time: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        f_max_ = f_max if f_max is not None else fs_ / 4.0
        freqs = np.geomspace(f_min, f_max_, n_freqs)
        freqs_out, times, W = dsp.cwt_scalogram(x, fs_, freqs=freqs, w=w)
        times = _absolute_times(times, t)
        # The frequency axis is chosen by n_freqs here, so only time is thinned
        # -- decimating a geometric axis would make its spacing meaningless.
        freqs_out, times, M = _decimate_surface(freqs_out, times, np.abs(W), None, max_time)
        return {"freqs": to_list(freqs_out), "times": to_list(times), "magnitude": to_list(M)}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/timefreq/wvd")
def timefreq_wvd(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    max_freq: Optional[int] = Form(None),
    max_time: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        if len(x) > 2048:
            raise HTTPException(status_code=422, detail=f"Signal too long for WVD ({len(x)} samples). Maximum is 2048.")
        freqs, times, WVD = dsp.wigner_ville(x, fs_)
        times = _absolute_times(times, t)
        freqs, times, W = _decimate_surface(freqs, times, WVD.T, max_freq, max_time)
        return {"freqs": to_list(freqs), "times": to_list(times), "wvd": to_list(W)}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/timefreq/spwvd")
def timefreq_spwvd(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    lag_samples: Optional[int] = Form(None),
    time_samples: Optional[int] = Form(None),
    max_freq: Optional[int] = Form(None),
    max_time: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        if len(x) > 2048:
            raise HTTPException(status_code=422, detail=f"Signal too long for SPWVD ({len(x)} samples). Maximum is 2048.")
        freqs, times, SPWVD = dsp.smoothed_pseudo_wv(x, fs_, lag_samples=lag_samples, time_samples=time_samples)
        times = _absolute_times(times, t)
        freqs, times, S = _decimate_surface(freqs, times, SPWVD.T, max_freq, max_time)
        return {"freqs": to_list(freqs), "times": to_list(times), "spwvd": to_list(S)}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── instantaneous ────────────────────────────────────────────────────────────


@app.post("/api/instantaneous")
def instantaneous(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    max_points: int = Form(DEFAULT_MAX_POINTS),
    view_start: Optional[float] = Form(None),   # the visible window, x-axis units
    view_end: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        envelope, phase, inst_freq = dsp.hilbert_attributes(x, fs_)
        # The signal and its envelope choose the sample points; phase and
        # instantaneous frequency ride along on the same ones. Letting a phase
        # ramp's extremes pick indices would spend the budget on the wrap
        # points, and an instantaneous frequency is meaningless read at a
        # different instant from the signal it belongs to.
        t_v, series = _view_window(t, [x, envelope, phase, inst_freq],
                                   view_start, view_end)
        t_d, series, dec = decimate_xy(t_v, series, max_points, drivers=[0, 1])
        return {
            "times": to_list(t_d),
            "signal": to_list(series[0]),
            "envelope": to_list(series[1]),
            "phase": to_list(series[2]),
            "inst_freq": to_list(series[3]),
            "n_total": len(t),
            "decimated": bool(dec),
            "view": None if view_start is None and view_end is None else [view_start, view_end],
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── EMD ─────────────────────────────────────────────────────────────────────


@app.post("/api/emd/decompose")
def emd_decompose(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    max_imfs: Optional[int] = Form(None),
    max_sifting: int = Form(10),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        imfs, residue = dsp.emd(x, max_imfs=max_imfs, max_sifting=max_sifting)
        return {"times": to_list(t), "imfs": to_list(imfs), "residue": to_list(residue)}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/emd/hht")
def emd_hht(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    max_imfs: Optional[int] = Form(None),
    max_sifting: int = Form(10),
    n_bins: int = Form(512),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        imfs, residue = dsp.emd(x, max_imfs=max_imfs, max_sifting=max_sifting)
        envelopes, inst_freqs = dsp.hht(imfs, fs_)
        marginal_freqs, marginal_spectrum = dsp.hht_marginal_spectrum(envelopes, inst_freqs, fs_, n_bins=n_bins)
        return {
            "times": to_list(t),
            "imfs": to_list(imfs),
            "residue": to_list(residue),
            "envelopes": to_list(envelopes),
            "inst_freqs": to_list(inst_freqs),
            "marginal_freqs": to_list(marginal_freqs),
            "marginal_spectrum": to_list(marginal_spectrum),
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── helpers: multi-channel ──────────────────────────────────────────────────


def get_multichannel(
    parsed: dict,
    time_col: int,
    signal_cols: list[int],
    fs_manual: Optional[float],
    pp: PreprocParams,
) -> tuple[np.ndarray, float, np.ndarray, list[str]]:
    """Return (data [n_ch × N], fs, times, labels)."""
    channels = []
    fs_out = None
    times_out = None
    labels = []
    for col in signal_cols:
        x, fs_, t = get_preprocessed(parsed, time_col, col, fs_manual, pp)
        channels.append(x)
        if fs_out is None:
            fs_out, times_out = fs_, t
        labels.append(parsed["column_names"][col])
    return np.array(channels), fs_out, times_out, labels


# ─── peaks ────────────────────────────────────────────────────────────────────


@app.post("/api/peaks/detect")
def peaks_detect(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    spectrum_type: str = Form("fft"),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    scaling: str = Form("amplitude"),
    prominence: Optional[float] = Form(None),
    distance_hz: Optional[float] = Form(None),
    max_peaks: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        if spectrum_type == "psd":
            freqs, spectrum = dsp.psd(x, fs_, window=window, nperseg=nperseg, scaling="density")
        else:
            freqs, spectrum, _ = _real_fft(x, fs_, window, scaling)

        from dspkit.peaks import find_peaks as _find_peaks, peak_bandwidth as _peak_bw
        # Default: no prominence filter, limit to top 20 by prominence ranking
        if max_peaks is None and prominence is None:
            max_peaks = 20
        peak_freqs, peak_vals, prominences = _find_peaks(
            freqs, spectrum,
            prominence=prominence, distance_hz=distance_hz, max_peaks=max_peaks,
        )
        bw_freqs, bandwidths, q_factors = _peak_bw(freqs, spectrum, peak_freqs)
        return {
            "freqs": to_list(freqs),
            "spectrum": to_list(spectrum),
            "peak_freqs": to_list(peak_freqs),
            "peak_values": to_list(peak_vals),
            "prominences": to_list(prominences),
            "bandwidths": to_list(bandwidths),
            "q_factors": to_list(q_factors),
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/peaks/harmonics")
def peaks_harmonics(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    scaling: str = Form("amplitude"),
    fundamental: float = Form(...),
    n_harmonics: int = Form(5),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        freqs, spectrum, _ = _real_fft(x, fs_, window, scaling)
        from dspkit.peaks import find_harmonics as _find_harmonics
        harm_freqs, harm_vals, orders = _find_harmonics(
            freqs, spectrum, fundamental, n_harmonics=n_harmonics,
        )
        return {
            "freqs": to_list(freqs),
            "spectrum": to_list(spectrum),
            "harmonic_freqs": to_list(harm_freqs),
            "harmonic_values": to_list(harm_vals),
            "orders": to_list(orders),
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── windowed statistics ──────────────────────────────────────────────────────


@app.post("/api/indicators")
def windowed_statistics(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    segment_duration: Optional[float] = Form(None),
    excess: bool = Form(True),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, signal_col, fs, pp)
        from dspkit.indicators import (
            spectral_entropy as _se, kurtosis as _kurt, skewness as _skew,
        )
        # Whole-record values, for the header line.
        freqs_psd, Pxx = dsp.psd(x, fs_, window=window, nperseg=nperseg)
        seg = segment_duration if segment_duration and segment_duration > 0 else None
        w = dsp.windowed_stats(x, fs_, window_duration=seg)
        k = w["kurtosis"] if excess else w["kurtosis"] + 3.0
        return {
            "spectral_entropy": float(_se(freqs_psd, Pxx)),
            "kurtosis": float(_kurt(x, excess=excess)),
            "skewness": float(_skew(x)),
            "rms": float(np.sqrt(np.mean(x ** 2))),
            "excess": bool(excess),
            # Per window, plotted at the window centres.
            "times": to_list(w["times"]),
            "w_rms": to_list(w["rms"]),
            "w_mean": to_list(w["mean"]),
            "w_peak": to_list(w["peak"]),
            "w_crest": to_list(w["crest_factor"]),
            "w_kurtosis": to_list(k),
            "w_dominant_freq": to_list(w["dominant_freq"]),
            "w_entropy": to_list(w["spectral_entropy"]),
            "window_duration": float(w["window_duration"]),
            "n_windows": int(len(w["times"])),
            "df": float(w["df"]),
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── multi-sensor ────────────────────────────────────────────────────────────


@app.post("/api/multisensor/correlation")
def multisensor_correlation(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if len(cols) < 2:
            raise ValueError("This needs at least 2 channels. Tick more of them in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        data, fs_, t, labels = get_multichannel(parsed, time_col, cols, fs, pp)
        from dspkit.multisensor import correlation_matrix as _corr_mat
        R = _corr_mat(data)
        return {"R": to_list(R), "labels": labels}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/multisensor/coherence_matrix")
def multisensor_coherence_mat(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if len(cols) < 2:
            raise ValueError("This needs at least 2 channels. Tick more of them in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cube, fs_, labels = get_cube(parsed, session_id, time_col, cols, fs, pp,
                                     window=window, nperseg=nperseg)
        freqs, C = cube.freqs, cube.coherence_matrix()
        n_ch = len(cols)
        pairs = []
        for i in range(n_ch):
            for j in range(i + 1, n_ch):
                pairs.append({
                    "label": f"{labels[i]} \u2013 {labels[j]}",
                    "Cxy": to_list(C[i, j, :]),
                })
        return {"freqs": to_list(freqs), "pairs": pairs, "labels": labels}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── FDD ──────────────────────────────────────────────────────────────────────
#
# Peak-picking defaults. These matter more than most defaults in the app,
# because every peak FDD returns arrives with a damping ratio and a mode shape
# attached — it *looks* like a result whether or not it is one. With no filter
# at all, the picker returned the ten most prominent local maxima of the SV1
# curve, which on a clean two-mode record meant the two real modes plus eight
# pieces of noise, indistinguishable in the table.
#
# Both thresholds were set from `test_2dof.csv`, whose modes are known to be at
# 10 and 25 Hz. There the true peaks have 19–27 dB prominence and 25–38 dB
# SV1/SV2 dominance, while every noise peak sits below 5 dB on both measures —
# so 6 dB separates them with a wide margin from either side. Running the same
# file with its force channels included (the documented trap, where FDD is
# meaningless) leaves nothing above either threshold, which is the right answer.

_FDD_MIN_PROMINENCE_DB = 6.0
_FDD_MIN_DOMINANCE_DB = 6.0
_FDD_MAX_PEAKS = 10


def _fdd_dominance_db(S: np.ndarray, indices: np.ndarray) -> np.ndarray:
    """
    How far SV1 stands above SV2 at each peak, in dB.

    A single dominant mode at a frequency line drives SV1 well clear of SV2;
    broadband noise leaves them comparable. This is the measure that catches a
    prominent-looking rise that isn't a mode at all.
    """
    idx = np.asarray(indices, dtype=int)
    if idx.size == 0:
        return np.zeros(0)
    sv1 = np.maximum(S[idx, 0], 1e-300)
    if S.shape[1] < 2:
        # One channel cannot express dominance; don't let the gate reject
        # everything on a degenerate input.
        return np.full(idx.size, np.inf)
    sv2 = np.maximum(S[idx, 1], 1e-300)
    return 10.0 * np.log10(sv1 / sv2)


@app.post("/api/fdd/analyze")
def fdd_analyze(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    window: str = Form("hann"),
    nperseg: int = Form(1024),
    prominence: Optional[float] = Form(None),
    distance_hz: Optional[float] = Form(None),
    max_peaks: Optional[int] = Form(None),
    freq_min: Optional[float] = Form(None),
    freq_max: Optional[float] = Form(None),
    mac_threshold: float = Form(0.8),
    n_crossings: int = Form(10),
    min_dominance_db: float = Form(_FDD_MIN_DOMINANCE_DB),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if len(cols) < 2:
            raise ValueError("This needs at least 2 channels. Tick more of them in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cube, fs_, labels = get_cube(parsed, session_id, time_col, cols, fs, pp,
                                     window=window, nperseg=nperseg)
        from dspkit.fdd import fdd_peak_picking, fdd_mode_shapes, efdd_damping

        freqs = cube.freqs
        S, U = cube.svd()
        freq_range = None
        if freq_min is not None and freq_max is not None:
            freq_range = (freq_min, freq_max)

        # Every local maximum in the SV1 curve, as the denominator for "n of m
        # candidates survived". Cheap, and it lets the panel say what was
        # discarded instead of silently presenting the remainder.
        _, all_candidates = fdd_peak_picking(
            freqs, S, distance_hz=distance_hz, freq_range=freq_range,
        )

        use_prominence = (
            prominence if prominence is not None else _FDD_MIN_PROMINENCE_DB
        )
        _max = max_peaks if max_peaks is not None else _FDD_MAX_PEAKS
        peak_freqs, peak_indices = fdd_peak_picking(
            freqs, S, prominence=use_prominence,
            distance_hz=distance_hz, max_peaks=_max, freq_range=freq_range,
        )

        # Second gate: at a real mode one shape dominates, so SV1 stands well
        # clear of SV2. Noise gives SV1 ≈ SV2. Prominence alone doesn't catch
        # this — a broad rise in a flat spectrum can be prominent and still be
        # nothing — which is how force channels used to yield "modes" at
        # 285/442/72 Hz with damping ratios attached.
        dominance = _fdd_dominance_db(S, peak_indices)
        if min_dominance_db > 0 and peak_indices.size:
            keep = dominance >= min_dominance_db
            peak_indices = peak_indices[keep]
            peak_freqs = peak_freqs[keep]
            dominance = dominance[keep]

        # Report modes in frequency order. dspkit returns them ranked by
        # prominence, which is right for truncating to max_peaks but wrong for
        # a table someone reads as a mode list.
        if peak_indices.size:
            order = np.argsort(peak_freqs)
            peak_indices = peak_indices[order]
            peak_freqs = peak_freqs[order]
            dominance = dominance[order]

        modes = fdd_mode_shapes(U, peak_indices)
        damping_ratios = []
        natural_freqs = []
        if len(peak_indices) > 0:
            try:
                dr, nf = efdd_damping(
                    freqs, S, U, peak_indices, fs_,
                    mac_threshold=mac_threshold, n_crossings=n_crossings,
                )
                damping_ratios = to_list(dr)
                natural_freqs = to_list(nf)
            except Exception:
                damping_ratios = [None] * len(peak_indices)
                natural_freqs = to_list(peak_freqs)

        return {
            "freqs": to_list(freqs),
            "S": to_list(S),
            "peak_freqs": to_list(peak_freqs),
            "modes": to_list(modes),
            "damping_ratios": damping_ratios,
            "natural_freqs": natural_freqs,
            "labels": labels,
            # What was required, and what didn't make it. A mode table is only
            # readable if the criteria behind it are visible — and an empty
            # result has to be distinguishable from a failed one.
            "peak_dominance_db": to_list(dominance),
            "criteria": {
                "prominence_db": float(use_prominence),
                "min_dominance_db": float(min_dominance_db),
                "max_peaks": int(_max),
                "defaulted": prominence is None,
                "n_candidates": int(np.size(all_candidates)),
                "n_accepted": int(peak_indices.size),
            },
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── statistics ───────────────────────────────────────────────────────────────


@app.post("/api/statistics/pdf")
def statistics_pdf(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: Optional[int] = Form(None),
    signal_cols: Optional[str] = Form(None),
    fs: Optional[float] = Form(None),
    bins: int = Form(50),
    bandwidth: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    Distribution of one or more channels.

    Comparing distributions is the usual reason to look at one, so this takes
    the whole selection and returns a list. `signal_col` still works on its own
    for a single channel.
    """
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)

        cols: list[int] = []
        if signal_cols:
            cols = [int(c) for c in json.loads(signal_cols)]
        if not cols and signal_col is not None:
            cols = [int(signal_col)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")

        from dspkit.statistics import pdf_estimate as _pdf, histogram as _hist
        signals = []
        for col in cols:
            x, fs_, _ = get_preprocessed(parsed, time_col, col, fs, pp)
            xi, density = _pdf(x, bandwidth=bandwidth)
            bin_centres, counts = _hist(x, bins=bins, density=True)
            signals.append({
                "name": parsed["column_names"][col],
                "xi": to_list(xi),
                "density": to_list(density),
                "bin_centres": to_list(bin_centres),
                "hist_density": to_list(counts),
            })
        return {"signals": signals}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/statistics/joint")
def statistics_joint(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col_x: int = Form(...),
    signal_col_y: int = Form(...),
    fs: Optional[float] = Form(None),
    bins: int = Form(50),
    kde: bool = Form(True),
    kde_masses: str = Form("[0.5, 0.9, 0.99]"),
    pp: PreprocParams = Depends(),
):
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, _ = get_preprocessed(parsed, time_col, signal_col_x, fs, pp)
        y, _, _ = get_preprocessed(parsed, time_col, signal_col_y, fs, pp)
        from dspkit.statistics import joint_histogram as _joint
        x_centres, y_centres, H = _joint(x, y, bins=bins, density=True)
        out = {
            "x_centres": to_list(x_centres),
            "y_centres": to_list(y_centres),
            "H": to_list(H),
            "xlabel": parsed["column_names"][signal_col_x],
            "ylabel": parsed["column_names"][signal_col_y],
        }
        if kde:
            k = _joint_kde(x, y, json.loads(kde_masses))
            if k is None:
                out["kde_note"] = (
                    "No density contours: these two channels are perfectly "
                    "related, so the samples lie on a line rather than "
                    "spreading over a plane."
                )
            else:
                out["kde"] = k
        return out
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/statistics/covariance")
def statistics_covariance(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if len(cols) < 2:
            raise ValueError("This needs at least 2 channels. Tick more of them in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        data, fs_, t, labels = get_multichannel(parsed, time_col, cols, fs, pp)
        from dspkit.statistics import covariance_matrix as _cov
        C = _cov(data)
        return {"C": to_list(C), "labels": labels}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


@app.post("/api/statistics/mahalanobis")
def statistics_mahalanobis(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    percentile: float = Form(99),
    pp: PreprocParams = Depends(),
):
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if len(cols) < 2:
            raise ValueError("This needs at least 2 channels. Tick more of them in the sidebar.")
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        data, fs_, t, labels = get_multichannel(parsed, time_col, cols, fs, pp)
        from dspkit.statistics import mahalanobis as _maha
        distances = _maha(data)
        threshold = float(np.percentile(distances, percentile))
        return {
            "times": to_list(t),
            "distances": to_list(distances),
            "threshold": threshold,
            "percentile": percentile,
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── normality ────────────────────────────────────────────────────────────────

_QQ_MAX_POINTS = 1500
_QQ_TAIL_KEEP = 250


def _thin_qq(theoretical, ordered):
    """
    Thin a Q-Q plot for display, keeping both tails intact.

    The tails are the whole reason to look at a Q-Q plot -- they are where a
    departure from normal shows up. Uniform subsampling drops exactly those
    points, so the extremes are kept in full and only the dense middle, where
    thousands of points overplot into a solid line anyway, is thinned.
    """
    n = len(ordered)
    if n <= _QQ_MAX_POINTS:
        return list(range(n))
    k = _QQ_TAIL_KEEP
    middle = np.linspace(k, n - k - 1, _QQ_MAX_POINTS - 2 * k).astype(int)
    return sorted(set(list(range(k)) + middle.tolist() + list(range(n - k, n))))


@app.post("/api/statistics/normality")
def statistics_normality(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col: Optional[int] = Form(None),
    signal_cols: Optional[str] = Form(None),
    fs: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    """Q-Q plot against a normal, plus normality indicators, per channel."""
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cols: list[int] = []
        if signal_cols:
            cols = [int(c) for c in json.loads(signal_cols)]
        if not cols and signal_col is not None:
            cols = [int(signal_col)]
        if not cols:
            raise ValueError("No channels are selected. Tick at least one in the sidebar.")

        signals = []
        for col in cols:
            x, _, _ = get_preprocessed(parsed, time_col, col, fs, pp)
            th, od, slope, intercept = dsp.qq_normal(x)
            keep = _thin_qq(th, od)
            signals.append({
                "name": parsed["column_names"][col],
                "qq": {
                    "theoretical": to_list(np.asarray(th)[keep]),
                    "ordered": to_list(np.asarray(od)[keep]),
                    "slope": float(slope),
                    "intercept": float(intercept),
                    "n_shown": len(keep),
                    "n_total": int(len(od)),
                },
                "normality": dsp.normality(x),
            })
        return {"signals": signals}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── multiple / partial coherence ─────────────────────────────────────────────


@app.post("/api/multisensor/coherence_conditioned")
def multisensor_coherence_conditioned(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    mode: str = Form("multiple"),          # "multiple" | "partial" | "error"
    target_col: int = Form(-1),            # "error" only: the channel explained
    nperseg: Optional[int] = Form(None),
    window: str = Form("hann"),
    pp: PreprocParams = Depends(),
):
    """
    How much of each channel the rest of the array already explains.

    "multiple" gives one curve per channel: the share of that channel linearly
    predicted by all the others, per frequency. "partial" gives the pairwise
    relationships with every other channel conditioned out, which separates a
    direct relationship from one running through a third sensor.

    "error" names one channel as the target and returns what is left of it
    after the others have explained what they can -- the same failure the
    coherence shows, but in the target's own units, where it can be judged.
    Coherence says where a model fails; only the error spectrum says whether
    that matters.
    """
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        parsed = resolve_parsed(file, session_id, orientation, header_row)

        if mode == "error":
            if len(cols) < 2:
                raise ValueError(
                    "The error spectrum needs at least 2 channels — one to "
                    "explain and one to explain it with."
                )
            if target_col not in cols:
                raise ValueError(
                    "The target channel must be one of the selected channels."
                )
            data, fs_, _t, labels = get_multichannel(parsed, time_col, cols, fs, pp)
            ti = cols.index(target_col)
            pred_idx = [i for i in range(len(cols)) if i != ti]

            # The library warns when the bias floor is large, and that warning
            # is the difference between reading this plot and misreading it.
            # Carry it to the panel instead of letting it die in the log.
            with _WARNINGS_LOCK, warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                r = dsp.error_spectrum(
                    data[ti], data[pred_idx], fs_, window=window, nperseg=nperseg)
            notes = [str(w.message) for w in caught
                     if issubclass(w.category, UserWarning)]

            return {
                "mode": "error",
                "freqs": to_list(r["freqs"]),
                "target": labels[ti],
                "predictors": [labels[i] for i in pred_idx],
                "target_psd": to_list(r["target_psd"]),
                "error_spectrum": to_list(r["error_spectrum"]),
                "coherence": to_list(r["coherence"]),
                "ordinary_coherence": [
                    {"name": labels[c], "values": to_list(r["ordinary_coherence"][i])}
                    for i, c in enumerate(pred_idx)],
                "input_condition": to_list(r["input_condition"]),
                "bias_floor": float(r["bias_floor"]),
                "n_segments": int(r["n_segments"]),
                "unexplained_variance": float(r["unexplained_variance"]),
                "unexplained_fraction": float(r["unexplained_fraction"]),
                "notes": notes,
            }

        if len(cols) < 3:
            raise ValueError(
                "Conditioned coherence needs at least 3 channels — with only two "
                "there is nothing to condition out, so use ordinary coherence."
            )
        cube, fs_, labels = get_cube(parsed, session_id, time_col, cols, fs, pp,
                                     window=window, nperseg=nperseg)

        if mode == "partial":
            freqs, C = cube.freqs, cube.partial_coherence()
            pairs = []
            for i in range(len(labels)):
                for j in range(i + 1, len(labels)):
                    pairs.append({"label": f"{labels[i]} - {labels[j]}",
                                  "values": to_list(C[i, j, :])})
            return {"mode": "partial", "freqs": to_list(freqs), "pairs": pairs,
                    "labels": labels}

        freqs, g2 = cube.freqs, cube.multiple_coherence()
        return {"mode": "multiple", "freqs": to_list(freqs), "labels": labels,
                "signals": [{"name": labels[i], "values": to_list(g2[i, :])}
                            for i in range(len(labels))]}
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))

# ─── FDD singular vectors at chosen frequencies ───────────────────────────────


@app.post("/api/fdd/vectors")
def fdd_vectors(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    freqs_wanted: str = Form(...),        # JSON list of frequencies [Hz]
    n_vectors: int = Form(1),
    window: str = Form("hann"),
    nperseg: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    Singular vectors of the CSD matrix at frequencies the user picked.

    The automatic peak picker answers "where are the modes"; this answers "give
    me the shape at exactly here", which is what you need when you disagree with
    the picker, or want the second singular vector at a frequency where two
    modes are close.

    Each requested frequency is snapped to the nearest analysis bin, and the bin
    actually used is returned alongside it -- silently rounding and not saying so
    would misreport which frequency a shape belongs to.
    """
    try:
        cols = [int(c) for c in json.loads(signal_cols)]
        if len(cols) < 2:
            raise ValueError("FDD needs at least 2 channels. Tick more of them in the sidebar.")
        wanted = [float(f) for f in json.loads(freqs_wanted)]
        if not wanted:
            raise ValueError("No frequencies picked. Click the plot to choose one.")

        parsed = resolve_parsed(file, session_id, orientation, header_row)
        cube, fs_, labels = get_cube(parsed, session_id, time_col, cols, fs, pp,
                                     window=window, nperseg=nperseg)
        freqs = cube.freqs
        S, U = cube.svd()

        n_ch = len(cols)
        n_vec = max(1, min(int(n_vectors), n_ch))

        points = []
        for fw in wanted:
            k = int(np.argmin(np.abs(freqs - fw)))
            vectors = []
            for v in range(n_vec):
                u = U[k, :, v]
                # A singular vector is defined up to an arbitrary complex phase.
                # Rotating so the largest-magnitude channel is real and positive
                # makes two shapes comparable instead of differing by a spin.
                ref = u[int(np.argmax(np.abs(u)))]
                if abs(ref) > 0:
                    u = u * np.conj(ref) / abs(ref)
                vectors.append({
                    "sv": v + 1,
                    "singular_value": float(S[k, v]),
                    "magnitude": to_list(np.abs(u)),
                    "phase_deg": to_list(np.angle(u, deg=True)),
                    "real": to_list(np.real(u)),
                    "imag": to_list(np.imag(u)),
                })
            points.append({
                "freq_requested": float(fw),
                "freq_used": float(freqs[k]),
                "bin": k,
                "vectors": vectors,
            })

        return {
            "labels": labels,
            "df": float(freqs[1] - freqs[0]) if len(freqs) > 1 else None,
            "n_vectors": n_vec,
            "points": points,
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))

_MI_MAX_EVALUATIONS = 400


# ─── mutual information ───────────────────────────────────────────────────────


@app.post("/api/crosssignal/mutual_information")
def crosssignal_mutual_information(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_col_x: int = Form(...),
    signal_col_y: int = Form(...),
    fs: Optional[float] = Form(None),
    k: int = Form(3),
    max_lag_s: float = Form(0.0),        # 0 = lag 0 only
    n_lags: int = Form(41),
    n_surrogates: int = Form(199),
    method: str = Form("shift"),
    pp: PreprocParams = Depends(),
):
    """
    Mutual information between two channels, optionally scanned over lag.

    Coherence only sees linear, same-frequency structure. Mutual information
    sees any dependence, which is the point of having it — but it is an
    estimate, not a transform, and a number in nats means nothing on its own.
    So the significance test travels with it: the same statistic recomputed on
    surrogates that destroy the relationship while keeping each signal's own
    distribution, giving a floor to read the value against.
    """
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, _ = get_preprocessed(parsed, time_col, signal_col_x, fs, pp)
        y, _, _ = get_preprocessed(parsed, time_col, signal_col_y, fs, pp)

        if max_lag_s and max_lag_s > 0:
            max_lag = int(round(max_lag_s * fs_))
            n = max(3, min(int(n_lags), 401))
            lags = np.unique(np.linspace(-max_lag, max_lag, n).astype(int))
        else:
            lags = np.array([0])

        # Cost is n_lags * n_surrogates nearest-neighbour searches, and each one
        # is O(N log N). A 21-lag scan with 49 surrogates is over a thousand
        # estimates -- minutes, from a button that gives no sign of it. Refuse
        # with the arithmetic shown rather than appearing to hang.
        budget = len(lags) * max(1, n_surrogates)
        if budget > _MI_MAX_EVALUATIONS:
            raise ValueError(
                f"That is {budget:,} estimates ({len(lags)} lags x {n_surrogates} "
                f"surrogates) and would take several minutes. Keep lags x surrogates "
                f"under {_MI_MAX_EVALUATIONS:,} — fewer lag steps, or fewer surrogates "
                f"while you explore."
            )

        mi = np.atleast_1d(dsp.mutual_information(x, y, k=k, lags=lags))
        sig = dsp.mi_significance(x, y, k=k, lags=lags,
                                  n_surrogates=n_surrogates, method=method)

        return {
            "lags_s": to_list(lags / fs_),
            "lags_samples": to_list(lags),
            "mi": to_list(mi),
            "x_label": parsed["column_names"][signal_col_x],
            "y_label": parsed["column_names"][signal_col_y],
            "significance": {
                "mi": float(sig["mi"]),
                "lag_samples": int(sig["lag"]),
                "lag_s": float(sig["lag"]) / fs_,
                "p_value": float(sig["p_value"]),
                "null_mean": float(sig["null_mean"]),
                "null_p95": float(sig["null_p95"]),
                "n_surrogates": int(sig["n_surrogates"]),
                "n_samples": int(sig["n_samples"]),
                "method": sig["method"],
                "k": int(sig["k"]),
                "interpretation": sig["interpretation"],
            },
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))



# ─── frequency response function ──────────────────────────────────────────────


@app.post("/api/frf/estimate")
def frf_estimate(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    fs: Optional[float] = Form(None),
    input_cols: str = Form(...),          # JSON list: one for SISO, several for MIMO
    output_col: int = Form(...),
    estimator: str = Form("H1"),
    window: str = Form("hann"),
    nperseg: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    Frequency response from measured excitation to measured response.

    One input gives the classic H1/H2/H3 estimators with coherence. Several
    gives the multi-input solution, where the individual curves are only
    meaningful if the inputs can be told apart -- which is what the returned
    condition number is for, since coherence stays high either way.
    """
    try:
        ins = [int(c) for c in json.loads(input_cols)]
        if not ins:
            raise ValueError("Pick at least one input channel.")
        if int(output_col) in ins:
            raise ValueError(
                "The output channel is also selected as an input. A channel "
                "cannot excite itself; pick a different output."
            )
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        y, fs_, _ = get_preprocessed(parsed, time_col, int(output_col), fs, pp)
        xs = [get_preprocessed(parsed, time_col, c, fs, pp)[0] for c in ins]
        names = [parsed["column_names"][c] for c in ins]

        if len(ins) == 1:
            r = dsp.frf(xs[0], y, fs_, estimator=estimator,
                        window=window, nperseg=nperseg)
            return {
                "mode": "siso",
                "freqs": to_list(r["freqs"]),
                "estimator": r["estimator"],
                "output": parsed["column_names"][int(output_col)],
                "inputs": [{
                    "name": names[0],
                    "magnitude": to_list(r["magnitude"]),
                    "phase_deg": to_list(r["phase_deg"]),
                }],
                "coherence": to_list(r["coherence"]),
            }

        r = dsp.frf_mimo(np.vstack(xs), y, fs_, window=window, nperseg=nperseg)
        return {
            "mode": "mimo",
            "freqs": to_list(r["freqs"]),
            "estimator": "H1 (multi-input)",
            "output": parsed["column_names"][int(output_col)],
            "inputs": [{
                "name": names[i],
                "magnitude": to_list(r["magnitude"][i]),
                "phase_deg": to_list(r["phase_deg"][i]),
                "ordinary_coherence": to_list(r["ordinary_coherence"][i]),
            } for i in range(len(ins))],
            "multiple_coherence": to_list(r["multiple_coherence"]),
            "input_condition": to_list(r["input_condition"]),
            "n_segments": r["n_segments"],
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── response spectrum ────────────────────────────────────────────────────────


@app.post("/api/response/spectrum")
def response_spectrum_endpoint(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    t_min: float = Form(0.05),
    t_max: float = Form(5.0),
    n_periods: int = Form(80),
    damping: str = Form("[0.02, 0.05, 0.10]"),   # JSON list of ratios
    pp: PreprocParams = Depends(),
):
    """Peak SDOF response against period, at one or more damping ratios."""
    try:
        zetas = [float(z) for z in json.loads(damping)]
        if not zetas:
            raise ValueError("Pick at least one damping ratio.")
        if any(not 0 <= z < 1 for z in zetas):
            raise ValueError("Damping ratios must be at least 0 and below 1.")
        if not 0 < t_min < t_max:
            raise ValueError("Periods must satisfy 0 < shortest < longest.")

        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, _ = get_preprocessed(parsed, time_col, int(signal_col), fs, pp)

        n_p = max(5, min(int(n_periods), 400))
        periods = np.logspace(np.log10(t_min), np.log10(t_max), n_p)

        # The solver is exact for the interpolated input; the interpolation is
        # not, and it fails below about 10*dt. Say so rather than drawing a
        # confident curve over periods the sample rate cannot support.
        dt = 1.0 / fs_
        limit = 10 * dt
        n_below = int(np.sum(periods < limit))

        with _WARNINGS_LOCK, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out = dsp.response_spectrum(x, fs_, periods=periods, zeta=np.array(zetas))

        curves = []
        for z in zetas:
            r = out[float(z)]
            curves.append({
                "zeta": z,
                "Sd": to_list(r["Sd"]), "Sv": to_list(r["Sv"]), "Sa": to_list(r["Sa"]),
                "PSv": to_list(r["PSv"]), "PSa": to_list(r["PSa"]),
            })
        return {
            "periods": to_list(periods),
            "curves": curves,
            "name": parsed["column_names"][int(signal_col)],
            "resolution_limit_s": float(limit),
            "n_below_limit": n_below,
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── log decrement ────────────────────────────────────────────────────────────


@app.post("/api/response/log_decrement")
def log_decrement_endpoint(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    n_peaks: Optional[int] = Form(None),
    floor_fraction: float = Form(0.05),
    source: str = Form("decay"),          # 'decay' | 'autocorrelation' | 'random_decrement'
    band_low: Optional[float] = Form(None),
    band_high: Optional[float] = Form(None),
    rdt_level_sd: float = Form(1.0),
    segment_length: Optional[int] = Form(None),
    max_lag_s: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    Damping by log decrement, from a decay or from ambient data.

    Log decrement needs a free decay. Ambient vibration is not one, so two
    routes turn it into one: the autocorrelation and the random decrement
    signature are both proportional to the free-decay response. Which to use is
    largely taste; they should agree, and disagreeing is informative.
    """
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        raw, fs_, t = get_preprocessed(parsed, time_col, int(signal_col), fs, pp)

        # Isolating one mode first is what makes any of this meaningful: the
        # method assumes a single decaying mode, and a raw record has several.
        src = raw
        if band_low and band_high:
            if not 0 < band_low < band_high < fs_ / 2:
                raise ValueError(
                    "Band must satisfy 0 < low < high < {:g} Hz (Nyquist).".format(fs_ / 2)
                )
            src = dsp.bandpass(raw, fs_, float(band_low), float(band_high),
                               order=4, zero_phase=True)

        info = {}
        if source == "autocorrelation":
            lags, acf = dsp.autocorrelation(src, fs=fs_, normalize=True)
            pos = lags >= 0
            x, t = acf[pos], lags[pos]
            if max_lag_s:
                keep = t <= float(max_lag_s)
                x, t = x[keep], t[keep]
            info = {"n_used": int(x.size)}
        elif source == "random_decrement":
            seg = int(segment_length) if segment_length else None
            rd = dsp.random_decrement(src, fs_,
                                      trigger_level=float(rdt_level_sd) * float(np.std(src)),
                                      segment_length=seg)
            x, t = rd["signature"], rd["tau"]
            info = {"n_segments": rd["n_segments"],
                    "trigger_level_sd": rd["trigger_level_sd"],
                    "segment_length": rd["segment_length"]}
        else:
            x = src
            if max_lag_s:
                keep = t <= t[0] + float(max_lag_s)
                x, t = x[keep], t[keep]

        r = dsp.log_decrement(x, fs_, n_peaks=n_peaks,
                              floor_fraction=float(floor_fraction))

        keep_n = min(len(x), 20000)
        step = max(1, len(x) // keep_n)
        return {
            "name": parsed["column_names"][int(signal_col)],
            "source": source,
            "band": [band_low, band_high] if (band_low and band_high) else None,
            "source_info": info,
            "times": to_list(np.asarray(t)[::step]),
            "signal": to_list(np.asarray(x)[::step]),
            "peak_times": to_list(r["peak_times"]),
            "peak_amplitudes": to_list(r["peak_amplitudes"]),
            "delta": r["delta"],
            "zeta": r["zeta"],
            "zeta_pct": r["zeta_pct"],
            "fd": r["fd"],
            "fn": r["fn"],
            "n_peaks_used": r["n_peaks_used"],
            "r_squared": r["r_squared"],
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── envelope spectrum ────────────────────────────────────────────────────────


@app.post("/api/envelope/spectrum")
def envelope_spectrum_endpoint(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    band_low: Optional[float] = Form(None),
    band_high: Optional[float] = Form(None),
    nperseg: Optional[int] = Form(None),
    max_freq: Optional[float] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    Spectrum of the signal's envelope, for finding a repeating impact.

    Also returns the band-kurtosis sweep, because choosing the band is the
    whole method and impulsiveness is what marks the right one.
    """
    try:
        parsed = resolve_parsed(file, session_id, orientation, header_row)
        x, fs_, t = get_preprocessed(parsed, time_col, int(signal_col), fs, pp)

        band = None
        if band_low is not None and band_high is not None:
            band = (float(band_low), float(band_high))

        freqs, spec, env = dsp.envelope_spectrum(x, fs_, band=band, nperseg=nperseg)

        # Only the low end is interesting: modulation rates, not the carrier.
        cutoff = float(max_freq) if max_freq else min(fs_ / 20.0, 200.0)
        keep = freqs <= cutoff

        # Where is the signal most impulsive? That band is usually the one to
        # demodulate, so it is offered rather than left to trial and error.
        n_bands = 12
        edges = np.linspace(0, fs_ / 2, n_bands + 1)
        sweep = []
        for i in range(n_bands):
            lo, hi = edges[i], edges[i + 1]
            if lo <= 0 or hi >= fs_ / 2:
                lo = max(lo, fs_ / 2 * 1e-3)
                hi = min(hi, fs_ / 2 * 0.999)
            if hi <= lo:
                continue
            try:
                bx = dsp.bandpass(x, fs_, lo, hi, order=4, zero_phase=True)
                sweep.append({"low": float(lo), "high": float(hi),
                              "kurtosis": float(dsp.kurtosis(bx))})
            except Exception:
                continue

        step = max(1, len(env) // 20000)
        return {
            "name": parsed["column_names"][int(signal_col)],
            "freqs": to_list(freqs[keep]),
            "spectrum": to_list(spec[keep]),
            "env_times": to_list(t[::step]),
            "envelope": to_list(env[::step]),
            "band": list(band) if band else None,
            "band_sweep": sweep,
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))


# ─── random decrement ─────────────────────────────────────────────────────────


@app.post("/api/response/random_decrement")
def random_decrement_endpoint(
    file: Optional[UploadFile] = None,
    session_id: Optional[str] = Form(None),
    orientation: str = Form("columns"),
    header_row: int = Form(-1),
    time_col: int = Form(-1),
    signal_cols: str = Form(...),
    signal_col: int = Form(...),
    fs: Optional[float] = Form(None),
    levels: str = Form("[1.0]"),           # trigger levels, in standard deviations
    condition: str = Form("level_up"),
    segment_length: Optional[int] = Form(None),
    band_low: Optional[float] = Form(None),
    band_high: Optional[float] = Form(None),
    cross_col: Optional[int] = Form(None),
    pp: PreprocParams = Depends(),
):
    """
    Free-decay signatures from ambient data, at one or more trigger levels.

    Several levels is the interesting case rather than a convenience. For a
    linear system the normalised signature does not depend on where you trigger,
    so signatures that separate once normalised are evidence the system is not
    behaving linearly -- and damping that rises or falls with trigger level is
    the classic amplitude-dependent signature. Each level is therefore fitted
    for damping as well, so the comparison is a number and not only a picture.
    """
    try:
        lv = [float(v) for v in json.loads(levels)]
        lv = [v for v in lv if v > 0]
        if not lv:
            raise ValueError("Give at least one trigger level, as a multiple of the standard deviation.")
        if len(lv) > 8:
            raise ValueError("At most 8 trigger levels at once.")

        parsed = resolve_parsed(file, session_id, orientation, header_row)
        raw, fs_, _ = get_preprocessed(parsed, time_col, int(signal_col), fs, pp)

        # A raw record carries several modes, which beat rather than decay. The
        # signature is only readable one mode at a time.
        src = raw
        if band_low and band_high:
            if not 0 < band_low < band_high < fs_ / 2:
                raise ValueError(
                    "Band must satisfy 0 < low < high < {:g} Hz (Nyquist).".format(fs_ / 2)
                )
            src = dsp.bandpass(raw, fs_, float(band_low), float(band_high),
                               order=4, zero_phase=True)

        other = None
        if cross_col is not None and int(cross_col) != int(signal_col):
            other, _, _ = get_preprocessed(parsed, time_col, int(cross_col), fs, pp)
            if band_low and band_high:
                other = dsp.bandpass(other, fs_, float(band_low), float(band_high),
                                     order=4, zero_phase=True)

        sd = float(np.std(src))
        seg = int(segment_length) if segment_length else None

        out = []
        tau = None
        for v in sorted(lv):
            try:
                rd = dsp.random_decrement(src, fs_, trigger_level=v * sd,
                                          segment_length=seg, condition=condition,
                                          y=other)
            except ValueError as e:
                out.append({"level_sd": v, "error": str(e)})
                continue
            tau = rd["tau"]
            sig = rd["signature"]
            entry = {
                "level_sd": v,
                "n_segments": rd["n_segments"],
                "signature": to_list(sig),
                "peak": float(np.max(np.abs(sig))),
            }
            # Damping per level: the number that makes the comparison concrete.
            try:
                ld = dsp.log_decrement(sig, fs_)
                entry.update({
                    "zeta_pct": ld["zeta_pct"], "fn": ld["fn"],
                    "r_squared": ld["r_squared"], "n_peaks": ld["n_peaks_used"],
                })
            except ValueError:
                entry["fit_error"] = "Not enough usable peaks in this signature to fit."
            out.append(entry)

        if tau is None:
            raise ValueError(
                "No trigger level produced a usable signature. Lower the levels, "
                "or use a longer record."
            )

        return {
            "name": parsed["column_names"][int(signal_col)],
            "cross_name": parsed["column_names"][int(cross_col)] if other is not None else None,
            "tau": to_list(tau),
            "levels": out,
            "condition": condition,
            "band": [band_low, band_high] if (band_low and band_high) else None,
            "sd": sd,
        }
    except HTTPException:
        raise
    except (ValueError, TypeError, ImportError, AttributeError, KeyError) as e:
        raise HTTPException(status_code=422, detail=friendly_error(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=friendly_error(e, unexpected=True))
