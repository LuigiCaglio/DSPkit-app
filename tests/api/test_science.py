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

    # Upsampling: band-limited by default, linear on request. Column 1 is a tone,
    # so its true value is known between the original samples as well.
    coarse = np.asarray(wave("win_start=0&win_end=2048")["signals"][0]["signal_proc"])
    fine = wave("target_fs=1024")
    y = np.asarray(fine["signals"][0]["signal_proc"])
    step = int(round(1024 / fs))
    close("upsampling keeps the original samples", y[::step][:len(coarse)], coarse, 1e-9)
    times = np.asarray(fine["times_proc"])
    inner = slice(64 * step, -64 * step)
    close("band-limited upsampling follows the tone", y[inner], np.cos(omega*times[inner]), 0.001)
    lin = np.asarray(wave("target_fs=1024&resample_method=linear")["signals"][0]["signal_proc"])
    close("linear upsampling is still straight lines", lin[step//2::step][:2000],
          (coarse[:2000] + coarse[1:2001]) / 2, 1e-9)

    # Uneven timestamps: a gap, or jitter, gets linear; rounding does not.
    index = np.arange(512)
    value = np.cos(2*np.pi*index/20)
    for label, stamps, even in (
            ("even", index/100, True),
            ("rounded", np.round(index/1024, 4), True),
            ("gapped", index/100 + (index >= 256)*0.5, False),
            ("jittered", index/100 + (index % 2)*0.002, False)):
        rows = "time,x\n" + "".join(f"{a!r},{b!r}\n" for a, b in zip(stamps.tolist(), value.tolist()))
        st, meta = post(base, "/api/session/create", {}, {"file": ("uneven.csv", rows.encode())})
        r.check(st == 200, f"{label} record loads")
        rec = dict(session_id=meta["session_id"], orientation=meta["orientation"],
                   header_row=meta["header_row"], time_col=0)
        rate = 4096
        got = {}
        for method in ("sinc", "linear"):
            st, out = post(base, f"/api/signal/timeseries?target_fs={rate}&resample_method={method}",
                           {**rec, "signal_cols": "[1]", "max_points": 0})
            r.check(st == 200, f"{label} {method} upsampling runs")
            got[method] = np.asarray(out["signals"][0]["signal_proc"])
        r.check(np.array_equal(got["sinc"], got["linear"]) == (not even),
                f"{label} timestamps: " + ("band-limited" if even else "falls back to linear"))
        st, out = post(base, "/api/signal/timing", rec)
        r.check(st == 200 and out == {"evenly_spaced": even}, f"{label} timing is reported", str(out))
        # A gap outside the trim does not count.
        st, out = post(base, "/api/signal/timing?win_start=0&win_end=200&win_unit=samples", rec)
        r.check(st == 200 and out["evenly_spaced"] == (label != "jittered"), f"{label} timing after trim")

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
    # Filters designed from an attenuation target. Column 5 is one tone at
    # 16 Hz plus one at 80 Hz: a design must keep the one in its passband
    # within the allowed loss and push the other below the target, both in the
    # reported response and in the filtered samples themselves.
    def tones_db(y):
        mid = slice(n//4, 3*n//4)
        return [20*np.log10(max(abs(2*np.dot(np.asarray(y)[mid], np.exp(-2j*np.pi*hz*t[mid]))/(n//2)), 1e-12))
                for hz in (16, 80)]

    targets = {
        "lowpass":  (dict(pass_edge=20, stop_edge=60), (0, 1)),
        "highpass": (dict(pass_edge=70, stop_edge=30), (1, 0)),
        "bandpass": (dict(pass_edge=12, pass_edge2=24, stop_edge=6, stop_edge2=48), (0, 1)),
        "bandstop": (dict(pass_edge=50, pass_edge2=110, stop_edge=75, stop_edge2=85), (0, 1)),
    }
    for kind, (edges, (kept, removed)) in targets.items():
        for family in ("butter", "cheby1", "cheby2", "ellip"):
            out = call("filter/apply", signal_col=5, filter_type=kind, design="target",
                       family=family, pass_loss=1, stop_atten=60, max_points=0, **edges)
            db = tones_db(out["signal_filtered"])
            info = out["design"]
            r.check(-1.02 <= db[kept] <= 0.01 and db[removed] <= -59.9
                    and min(info["passband_db"]) >= -1.01 and max(info["stopband_db"]) <= -59.99,
                    f"{kind} {family} meets its target on a signal",
                    f"kept {db[kept]:.3f} dB, removed {db[removed]:.1f} dB, order {info['order']}")

    edges = dict(pass_edge=20, stop_edge=60)
    for zero_phase in ("true", "false"):
        d = call("filter/design", fs=fs, kind="lowpass", family="butter", pass_loss=3,
                 stop_atten=40, zero_phase=zero_phase, **edges)
        at = lambda hz: d["response_db"][d["freqs"].index(hz)]
        r.check(-3.01 <= at(20) <= -2 and at(60) <= -39.99,
                f"total response at both edges, zero_phase={zero_phase}",
                f"{at(20):.3f} dB and {at(60):.1f} dB over {d['passes']} pass(es)")

    chain = ("lp_mode=target&lp_pass=20&lp_stop=60&lp_loss=1&lp_atten=60&lp_family=ellip"
             "&hp_mode=target&hp_pass=8&hp_stop=2&hp_loss=1&hp_atten=40")
    db = tones_db(wave(chain, 5)["signals"][0]["signal_proc"])
    r.check(-2.02 <= db[0] <= 0.01 and db[1] <= -59.9, "preprocessing applies both target steps",
            f"16 Hz {db[0]:.3f} dB, 80 Hz {db[1]:.1f} dB")
    status, out = post(base, "/api/filter/apply", {**fields, "signal_col": 5, "filter_type": "lowpass",
                       "design": "target", "pass_edge": 20, "stop_edge": 20.2, "stop_atten": 90})
    r.check(status == 422 and "more than 50 poles" in out.get("detail", ""), "impractical target is refused")

    return r.report()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
