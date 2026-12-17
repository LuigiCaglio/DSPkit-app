"""Deterministic physical checks against the running app. Requires backend dependencies."""
import io
import sys
import json
import numpy as np
from scipy import signal
from http_util import post, Results


def recording(base, columns, fs, origin=0):
    buf = io.StringIO()
    t = origin + np.arange(len(columns[0])) / fs
    header = "time," + ",".join(f"s{i}" for i in range(len(columns)))
    np.savetxt(buf, np.column_stack([t, *columns]), fmt="%.16g", delimiter=",",
               comments="", header=header)
    status, meta = post(base, "/api/session/create", {}, {"file": ("audit.csv", buf.getvalue().encode())})
    if status != 200:
        raise RuntimeError(meta)
    return dict(session_id=meta["session_id"], orientation=meta["orientation"],
                header_row=meta["header_row"], time_col=0, fs=fs)


def main(base):
    r = Results()
    fs = 256
    n = 4096
    t = np.arange(n) / fs
    omega = 2*np.pi*16
    tone = np.cos(omega*t)
    noise = np.random.default_rng(42).standard_normal(n)
    mixed = tone + np.cos(2*np.pi*80*t)
    shifted = np.r_[np.zeros(9), noise[:-9]]
    damp = np.exp(-0.02*omega*t) * np.cos(omega*np.sqrt(1-0.02**2)*t)
    leakage = np.cos(2*np.pi*16.03*t)
    fields = recording(base, [tone, noise, 2.5*noise, shifted, mixed, damp, leakage, -2*tone], fs, 4)

    def call(path, **args):
        st, out = post(base, "/api/"+path, {**fields, **args})
        if st != 200:
            raise RuntimeError((path, st, str(out)[:200]))
        return out

    def close(label, actual, expected, tolerance):
        err = np.max(np.abs(np.asarray(actual)-expected))
        r.check(err <= tolerance, label, f"max error {err:.4g}")

    def wave(query, col=1):
        return call("signal/timeseries?"+query, signal_cols=json.dumps([col]), max_points=0)

    view = call("signal/timeseries?target_fs=128", signal_cols="[1]", max_points=32,
                view_start=5, view_end=7)
    r.check(view.get("view_samples") == [256, 769], "zoom uses source clock before resampling")
    sub = wave("win_start=256&win_end=769")["times_proc"]
    r.check(len(sub) == 513 and sub[0] == 5 and sub[-1] == 7, "selected interval includes both endpoints")
    low = wave("lp_cutoff=32&lp_order=4", 5)["signals"][0]["signal_proc"]
    expected = signal.sosfiltfilt(signal.butter(4, 32, fs=fs, output="sos"), mixed)
    close("Butterworth, forward and reverse", low[256:-256], expected[256:-256], 1e-8)
    for target in (128, 512):
        data = wave(f"target_fs={target}", 5)
        times = np.asarray(data["times_proc"])
        close(f"{target} Hz sampling grid", times, 4+np.arange(len(times))/target, 1e-10)
        r.check(times[-1] <= 4+t[-1], "resampling stays inside available timestamps")
        if target == 128:
            y = np.asarray(data["signals"][0]["signal_proc"])
            close("anti-alias rejection and amplitude", y[128:-128], np.cos(omega*times[128:-128]), 0.002)

    for order in (-2,-1,1,2):
        y = wave(f"calculus_order={order}")["signals"][0]["signal_proc"]
        # Independently evaluate the padded operator with a two-sided DFT.
        w = 2*np.pi*np.fft.fftfreq(2*n, 1/fs)
        coeff = np.fft.fft(tone-tone.mean(), 2*n)
        coeff[0] = 0
        coeff[1:] *= (1j*w[1:])**order
        reference = np.fft.ifft(coeff).real[:n]
        if order < 0:
            reference = signal.detrend(reference)
        close(f"calculus order {order}, padded reference", y, reference, 1e-8)
        # Exclude endpoint discontinuities from the steady-state gain check.
        interior = slice(n//4, 3*n//4)
        gain = 4*np.dot(y[interior], np.exp(-1j*omega*t[interior]))/n
        close(f"calculus order {order}, complex gain", gain/(1j*omega)**order, 1, 0.0001)

    psd = call("spectral/psd", signal_cols="[2]", nperseg=256)
    f, p = signal.welch(noise, fs, window="hann", nperseg=256)
    close("Welch density", psd["signals"][0]["Pxx"], p, 1e-10)
    leakage_power = []
    for window in ("boxcar","hann"):
        fft = call("spectral/fft", signal_cols="[7]", window=window, max_points=0)
        amp = np.asarray(fft["signals"][0]["amplitude"])
        leakage_power.append(np.sum(amp[np.abs(np.asarray(fft["freqs"])-16.03)>1]**2))
    r.check(leakage_power[1] < leakage_power[0]*0.001, "Hann suppresses distant leakage")
    pair = dict(signal_col_x=2, signal_col_y=4)
    corr = call("spectral/cross_correlation", **pair)
    close("delayed response gives positive lag", corr["lags"][np.argmax(corr["ccf"])], 9/fs, 1e-12)
    coh = call("spectral/coherence", **pair, nperseg=256)
    close("coherence of delayed noise", coh["Cxy"], signal.coherence(noise,shifted,fs,nperseg=256)[1], 1e-9)
    for method in ("H1","H2","H3"):
        h = call("frf/estimate", signal_cols="[2,3]",input_cols="[2]", output_col=3, estimator=method, nperseg=256)
        close(method+" gain", h["inputs"][0]["magnitude"], 2.5, 1e-10)
        close(method+" phase", h["inputs"][0]["phase_deg"], 0, 1e-9)

    for kind in ("stft","fsst","cwt","wvd","spwvd"):
        opts = dict(f_min=4,f_max=64,n_freqs=33) if kind=="cwt" else {}
        d = call("timefreq/"+kind+"?win_end=1024", signal_col=1, nperseg=128, max_time=100, **opts)
        z = np.asarray(d.get("magnitude",d.get("wvd",d.get("spwvd"))))
        ridge = np.argmax(np.median(np.abs(z[:,2:-2]),axis=1))
        close(kind+" stationary ridge", d["freqs"][ridge], 16, 0.51)
        r.check(4 <= d["times"][0] <= d["times"][-1] <= 8.01, kind+" absolute time axis")
    fdd = call("fdd/analyze",signal_cols="[1,8]", nperseg=256)
    sv = np.asarray(fdd["S"])
    if sv.shape[0] != len(fdd["freqs"]):
        sv = sv.T
    i = np.argmax(sv[:,0])
    close("FDD dominant frequency", fdd["freqs"][i], 16, 1e-10)
    r.check(sv[i,1] < sv[i,0]*1e-9, "one source gives rank one")
    decay = call("response/log_decrement",signal_cols="[6]",signal_col=6,n_peaks=10)
    close("log decrement, 2% damping",decay["zeta"],0.02,0.0002)
    close("undamped natural frequency",decay["fn"],16,0.03)
    return r.report()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
