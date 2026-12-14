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
  import { untrack } from 'svelte'
  import { camera, render, pick } from './scene3d.js'

  let { scene = null, bounds = null, view = '3D', legend = [], textColor = null,
        axes = null, triad = true, background = null } = $props()

  let wrapEl = $state(null)
  let canvasEl = $state(null)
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

  export function draw() {
    if (!canvasEl || !scene || !bounds) return
    const dpr = window.devicePixelRatio || 1
    const w = canvasEl.clientWidth, h = canvasEl.clientHeight
    if (!w || !h) return
    if (canvasEl.width !== Math.round(w * dpr) || canvasEl.height !== Math.round(h * dpr)) {
      canvasEl.width = Math.round(w * dpr)
      canvasEl.height = Math.round(h * dpr)
    }
    const ctx = canvasEl.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    render(ctx, w, h, scene, cam, bounds, opts())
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

  function hover(e) {
    if (!scene || !bounds) return
    const r = canvasEl.getBoundingClientRect()
    tip = pick(scene, cam, bounds, canvasEl.clientWidth, canvasEl.clientHeight,
               e.clientX - r.left, e.clientY - r.top, opts())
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
  <canvas
    bind:this={canvasEl}
    onpointerdown={onPointerDown}
    onpointermove={onPointerMove}
    onpointerup={onPointerUp}
    onpointercancel={onPointerUp}
    onpointerleave={() => { tip = null }}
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
  canvas { display: block; width: 100%; height: 100%; cursor: grab; touch-action: none; }
  canvas:active { cursor: grabbing; }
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
