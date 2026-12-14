# Third-party licences

The built frontend in `frontend/dist/` bundles code from other packages. Their
licences require that their copyright notices go with copies of the code. The
build writes the full list, with each package's version, licence and licence
text, to [`frontend/dist/THIRD_PARTY_NOTICES.txt`](frontend/dist/THIRD_PARTY_NOTICES.txt)
(`frontend/scripts/third-party-notices.mjs`).

It lists the packages Vite bundled: Plotly.js and its dependencies (only the
trace types registered in `frontend/src/lib/plotly.js`), Svelte and its
runtime. Every one is under the MIT or BSD-3-Clause licence.

To keep it that way, the app registers no WebGL or 3D Plotly trace type
(those load packages under ISC, Zlib and other licences): the 3D surface of
the time-frequency tabs is drawn by the app's own renderer
(`frontend/src/lib/scene3d.js`, `Surface3D.svelte`). The three matrix functions
Plotly's core takes from gl-mat4 (Zlib) come from `frontend/src/vendor/mat4`,
written for this app and tested against gl-mat4. Should a 3D trace be
registered again, the build appends the licences of the packages inside
Plotly's pre-built 3D bundle from
`frontend/licenses/plotly-stackgl-<version>.txt` (written by
`node frontend/scripts/stackgl-notices.mjs`).

The Python packages the backend needs (FastAPI MIT, uvicorn BSD-3-Clause,
python-multipart Apache-2.0, NumPy BSD-3-Clause, SciPy BSD-3-Clause) are not
included in this repository; they are installed from PyPI under their own
licences. The DSPkit wheel in `vendor/` is by the same author as this app and
is MIT licensed (see its `LICENSE`).
