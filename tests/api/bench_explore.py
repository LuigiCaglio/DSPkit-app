"""Warm local HTTP timing on a dedicated test server, including JSON decoding."""
import sys
import time
import statistics
import json
import numpy as np
from http_util import post
from test_science import recording


def benchmark(base, rows, channels):
    fs = 1024
    t = np.arange(rows)/fs
    fields = recording(base, [np.sin(2*np.pi*(i+3)*t) for i in range(channels)],fs)
    fields.update(signal_cols=json.dumps(list(range(1,channels+1))), include_raw="false",
                  max_points=2000)
    for name,query in [("overview",""), ("filtered zoom","?lp_cutoff=40&lp_order=4")]:
        timings = []
        for i in range(7):
            start = time.perf_counter()
            span = dict(view_start=i,view_end=i+2) if query else {}
            status, data = post(base,"/api/signal/timeseries"+query,{**fields,**span})
            assert status == 200 and len(data["signals"]) == channels
            timings.append(1000*(time.perf_counter()-start))
        print(f"{rows} x {channels} {name} warm median {statistics.median(timings[1:]):.1f} ms",
              flush=True)


if __name__ == "__main__":
    for size in [(65536, 4), (131072, 12)]:
        benchmark(sys.argv[1], *size)
