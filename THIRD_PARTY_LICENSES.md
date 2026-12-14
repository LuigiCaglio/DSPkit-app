# Third-party licences

The built frontend in `frontend/dist/` bundles code from other packages. Their
licences require that their copyright notices go with copies of the code. The
build writes the full list, with each package's version, licence and licence
text, to [`frontend/dist/THIRD_PARTY_NOTICES.txt`](frontend/dist/THIRD_PARTY_NOTICES.txt)
(`frontend/scripts/third-party-notices.mjs`).

That list has two parts:

- the packages Vite bundled: Plotly.js and its dependencies (only the trace
  types registered in `frontend/src/lib/plotly.js`), Svelte and its runtime;
- the packages inside `plotly.js/stackgl_modules/index.js`, which Plotly
  pre-builds and its 3D surface plot loads. Vite sees that file as one module,
  so their licences come from `frontend/licenses/plotly-stackgl-<version>.txt`,
  written by `node frontend/scripts/stackgl-notices.mjs`. Rerun it after
  changing the plotly.js version; the build stops if the file is missing.

Every licence in it is permissive: MIT, BSD-3-Clause, ISC, Zlib, Apache-2.0,
Unlicense and the Boost Software License.

The Python packages the backend needs (FastAPI MIT, uvicorn BSD-3-Clause,
python-multipart Apache-2.0, NumPy BSD-3-Clause, SciPy BSD-3-Clause) are not
included in this repository; they are installed from PyPI under their own
licences. The DSPkit wheel in `vendor/` is by the same author as this app and
is MIT licensed (see its `LICENSE`).
