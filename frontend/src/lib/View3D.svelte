<script>
  // A 3D view drawn by scene3d.js on a canvas that fills its container.
  // Drag to rotate, shift-drag or right-drag to pan, wheel to zoom,
  // double-click to return to the last preset view. Hovering a point that
  // carries `hover` text (or a scene.hoverPoints entry) shows that text.
  //
  // scene / bounds: see scene3d.js. Pass them as plain objects ($state.raw):
  // the view redraws when either is replaced. view: a preset's name or
  // { yaw, pitch }. axes: the axis box (scene3d.js render opts.axes), or
  // null for none. legend: [{ label, color }], drawn in the top-left corner.
  //
  // A scene may carry `faces` ({ positions, colors }, see gl3d.js): those are
  // drawn with WebGL, between a back canvas (background, grid) and the front
  // one (everything else). Without WebGL the scene's `tris` are drawn instead.
  import { untrack } from 'svelte'
  import { camera, render, pick, fillOf } from './scene3d.js'
  import { createFaceRenderer } from './gl3d.js'

  let { scene = null, bounds = null, view = '3D', legend = [], textColor = null,
        axes = null, triad = true, background = null } = $props()

  let wrapEl = $state(null)
  let canvasEl = $state(null)
  let backEl = $state(null)
  let glEl = $state(null)
  let glr = null                 // the WebGL face renderer, once glEl exists
  let glFailed = false
  const useGL = $derived(!!scene?.faces)
  let tip = $state(null)
  // Not $state: the camera changes on every mouse move, and only the canvas
  // shows it. The view given at mount is the starting preset; setView changes it.
  let preset = untrack(() => view)
  let cam = camera(preset)
  let frame = 0

  export function setView(v) {
    preset = v
    cam = camera(v)
    draw()
  }

  /** The current camera, for drawing the same view elsewhere (an export). */
  export function getCamera() {
    return { ...cam }
  }

  const opts = () => ({ triadTextColor: textColor, axes, triad, background })

  function ctx2d(el, w, h, dpr) {
    if (el.width !== Math.round(w * dpr) || el.height !== Math.round(h * dpr)) {
      el.width = Math.round(w * dpr)
      el.height = Math.round(h * dpr)
    }
    const ctx = el.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    return ctx
  }

  /** The WebGL renderer, made on first use; null without WebGL. */
  function faceRenderer() {
    if (!glr && !glFailed && glEl) {
      try { glr = createFaceRenderer(glEl) } catch { glr = null }
      if (!glr) glFailed = true
    }
    return glr
  }

  export function draw() {
    if (!canvasEl || !scene || !bounds) return
    const dpr = window.devicePixelRatio || 1
    const w = canvasEl.clientWidth, h = canvasEl.clientHeight
    if (!w || !h) return
    const o = opts()
    const gl = useGL ? faceRenderer() : null
    if (gl && backEl) {
      render(ctx2d(backEl, w, h, dpr), w, h, scene, cam, bounds, { ...o, layer: 'back' })
      gl.setFaces(scene.faces)
      gl.draw(cam, bounds, w, h, fillOf(o), dpr)
      render(ctx2d(canvasEl, w, h, dpr), w, h, { ...scene, tris: [] }, cam, bounds, { ...o, layer: 'front' })
    } else {
      render(ctx2d(canvasEl, w, h, dpr), w, h, scene, cam, bounds, o)
    }
  }

  /** The view as drawn, every layer in one canvas at device resolution. */
  export function snapshot() {
    draw()
    const out = document.createElement('canvas')
    out.width = canvasEl.width
    out.height = canvasEl.height
    const ctx = out.getContext('2d')
    for (const el of [backEl, glEl, canvasEl]) {
      if (el && el.width === out.width && el.height === out.height && (el === canvasEl || (useGL && glr))) {
        ctx.drawImage(el, 0, 0)
      }
    }
    return out
  }

  // One redraw per display frame, however many mouse events arrive.
  function schedule() {
    if (frame) return
    frame = requestAnimationFrame(() => { frame = 0; draw() })
  }

  $effect(() => {
    scene; bounds; axes; background
    draw()
  })

  $effect(() => {
    if (!wrapEl) return
    const ro = new ResizeObserver(() => draw())
    ro.observe(wrapEl)
    return () => { ro.disconnect(); if (frame) cancelAnimationFrame(frame) }
  })

  let drag = null

  function onPointerDown(e) {
    if (e.button !== 0 && e.button !== 2) return
    canvasEl.setPointerCapture(e.pointerId)
    drag = { x: e.clientX, y: e.clientY, pan: e.shiftKey || e.button === 2 }
    tip = null
  }

  function onPointerMove(e) {
    if (!drag) {
      hover(e)
      return
    }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y
    drag.x = e.clientX
    drag.y = e.clientY
    if (drag.pan) {
      cam.panX += dx
      cam.panY += dy
    } else {
      cam.yaw -= dx * 0.5
      cam.pitch = Math.max(-90, Math.min(90, cam.pitch + dy * 0.5))
    }
    schedule()
  }

  // A surface has tens of thousands of hover targets: look once per frame,
  // at the latest mouse position.
  let hoverAt = null, hoverFrame = 0
  function hover(e) {
    if (!scene || !bounds) return
    const r = canvasEl.getBoundingClientRect()
    hoverAt = [e.clientX - r.left, e.clientY - r.top]
    if (hoverFrame) return
    hoverFrame = requestAnimationFrame(() => {
      hoverFrame = 0
      if (!hoverAt || drag) return
      tip = pick(scene, cam, bounds, canvasEl.clientWidth, canvasEl.clientHeight,
                 hoverAt[0], hoverAt[1], opts())
    })
  }

  function onPointerUp(e) {
    if (drag && canvasEl.hasPointerCapture(e.pointerId)) canvasEl.releasePointerCapture(e.pointerId)
    drag = null
  }

  function onWheel(e) {
    e.preventDefault()
    cam.zoom = Math.max(0.1, Math.min(50, cam.zoom * Math.exp(-e.deltaY * 0.0015)))
    tip = null
    schedule()
  }
</script>

<div class="view3d" bind:this={wrapEl}>
  {#if useGL}
    <canvas class="layer" bind:this={backEl}></canvas>
    <canvas class="layer" bind:this={glEl}></canvas>
  {/if}
  <canvas
    class="front"
    bind:this={canvasEl}
    onpointerdown={onPointerDown}
    onpointermove={onPointerMove}
    onpointerup={onPointerUp}
    onpointercancel={onPointerUp}
    onpointerleave={() => { tip = null; hoverAt = null }}
    onwheel={onWheel}
    ondblclick={() => setView(preset)}
    oncontextmenu={(e) => e.preventDefault()}
  ></canvas>
  {#if legend.length}
    <div class="legend">
      {#each legend as item}
        <span><i style="background:{item.color}"></i>{item.label}</span>
      {/each}
    </div>
  {/if}
  {#if tip}
    <div class="tip" style="left:{tip.x + 12}px; top:{tip.y - 10}px">{tip.text}</div>
  {/if}
</div>

<style>
  .view3d { position: relative; width: 100%; height: 100%; overflow: hidden; }
  canvas { display: block; width: 100%; height: 100%; }
  .layer { position: absolute; inset: 0; pointer-events: none; }
  .front { position: relative; cursor: grab; touch-action: none; }
  .front:active { cursor: grabbing; }
  .legend {
    position: absolute; top: 0.4rem; left: 0.5rem;
    display: flex; flex-direction: column; gap: 0.15rem;
    font-size: 0.7rem; color: var(--text-secondary); pointer-events: none;
  }
  .legend i {
    display: inline-block; width: 8px; height: 8px; border-radius: 50%;
    margin-right: 0.35rem; vertical-align: middle;
  }
  .tip {
    position: absolute; pointer-events: none; white-space: nowrap;
    padding: 0.15rem 0.4rem; border-radius: 3px; font-size: 0.72rem;
    background: rgba(20, 24, 36, 0.92); color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 0.15);
  }
</style>
