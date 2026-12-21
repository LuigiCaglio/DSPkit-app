<script>
  import TargetFields from './TargetFields.svelte'
  import DesignReadout from './DesignReadout.svelte'
  import { preprocSpec, isTarget } from './filterTarget.js'

  const keysFor = k => ({ family: k + 'Family', passEdge: k + 'Pass', stopEdge: k + 'Stop',
                          loss: k + 'Loss', atten: k + 'Atten' })
  let { canUndo, canRedo, bypass, toggleBypass, moveChain, preproc, fs = null, onchange = null, unevenTimes = false } = $props()
  let open = $state(true)

  // filtfilt runs the filter forwards and backwards, so the order you asked for
  // is doubled and the -3 dB point sits inside the nominal cutoff. Say so
  // rather than let the number on screen quietly mean something else.
  let effOrder = $derived(preproc.zeroPhase ? 2 : 1)

  const ORDERS = [2, 3, 4, 5, 6, 8]

  // The anti-alias filter runs after these steps, at 0.4 x the new rate.
  const resampleCuts = edge => preproc.resampleEnabled && preproc.targetFs && fs &&
    preproc.targetFs < fs && edge > 0.4 * preproc.targetFs
  // Which cutoff filter the zero-phase note can quote an effective order for.
  let noted = $derived(preproc.hpEnabled && !isTarget(preproc, 'hp') ? preproc.hpOrder
    : preproc.lpEnabled && !isTarget(preproc, 'lp') ? preproc.lpOrder : null)

  /** Re-run the current analysis when a setting actually changes. */
  const touched = () => queueMicrotask(() => onchange?.(true))

  /**
   * For a step's checkbox: re-run only if the step has a value to act on.
   * Ticking an empty step just reveals its field, so nothing changes until
   * a number is typed — and unticking it then changes nothing either.
   */
  const toggled = value => queueMicrotask(() => onchange?.(value != null && value !== ''))
  let tip = $state(null)
  function showTip(button, id) {
    const rect = button.getBoundingClientRect()
    tip = {
      id,
      left: Math.max(8, Math.min(rect.right + 8, window.innerWidth - 248)),
      top: Math.max(8, Math.min(rect.top - 8, window.innerHeight - 130))
    }
  }
  function hideTip() { tip = null }

  $effect(() => {
    if (!tip) return
    window.addEventListener('scroll', hideTip, true)
    return () => window.removeEventListener('scroll', hideTip, true)
  })
</script>

<svelte:window onresize={hideTip} onkeydown={e => { if (e.key === 'Escape') hideTip() }} />

{#snippet help(id, label, description)}
  <button type="button" class="help-dot" aria-label={'Help for ' + label}
    aria-describedby={'tip-' + id}
    onmouseenter={e => showTip(e.currentTarget, id)} onmouseleave={hideTip}
    onfocus={e => showTip(e.currentTarget, id)} onblur={hideTip}
    onclick={e => showTip(e.currentTarget, id)}>?</button>
  <span role="tooltip" id={'tip-' + id} hidden={tip?.id !== id}
    style:left={tip?.left + 'px'} style:top={tip?.top + 'px'}>{description}</span>
{/snippet}

<hr />
<div style="padding: 0 12px">
  <button
    class="sidebar-btn"
    style="padding:6px 0;width:100%;text-align:left;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--text-muted);display:flex;justify-content:space-between"
    onclick={() => open = !open}
  >
    Preprocessing
    <span>{open ? '▲' : '▼'}</span>
  </button>
</div>

<div class="chain-actions">
  <button class="btn-ghost" disabled={!canUndo} onclick={() => moveChain(true)}>Undo</button>
  <button class="btn-ghost" disabled={!canRedo} onclick={() => moveChain(false)}>Redo</button>
  <button class="btn-ghost" aria-pressed={bypass} onclick={toggleBypass}
    title="Temporarily skip all preprocessing, including trimming">{bypass ? 'Resume' : 'Bypass'}</button>
</div>
{#if bypass}
  <p class="bypass-note" role="status">Preprocessing bypassed. Showing original data.</p>
{/if}
{#if open}
  <fieldset disabled={bypass} style="min-width:0;border:0">
  <div class="parse-opts" style="gap:10px">

    <!-- Window -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <input type="checkbox" id="win-en" bind:checked={preproc.windowEnabled} onchange={touched} />
        <label for="win-en" style="margin:0;font-size:12px;color:var(--text-secondary)">Trim to range</label>
        {@render help('win', 'Trim to range', 'Keep only the selected time or sample range for analysis. The original file stays intact.')}
        {#if preproc.windowEnabled}
          <select bind:value={preproc.winUnit} onchange={touched} style="margin-left:auto;min-width:80px;font-size:11px;padding:3px 5px">
            <option value="samples">samples</option>
            <option value="time">seconds</option>
          </select>
        {/if}
      </div>
      {#if preproc.windowEnabled}
        <div style="display:flex;gap:6px;align-items:center">
          <input type="number" bind:value={preproc.winStart} onchange={touched} placeholder="start" min="0" step="1" style="width:72px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:12px">→</span>
          <input type="number" bind:value={preproc.winEnd} onchange={touched} placeholder="end" min="0" step="1" style="width:72px;font-size:12px" />
        </div>
      {/if}
    </div>

    <!-- Resample -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <!-- Ticking only reveals the field: with no rate typed there is nothing
             to resample to, so nothing re-runs until one is. -->
        <input type="checkbox" id="rs-en" bind:checked={preproc.resampleEnabled}
               onchange={() => toggled(preproc.targetFs)} />
        <label for="rs-en" style="margin:0;font-size:12px;color:var(--text-secondary)">Resample</label>
        {@render help('rs', 'Resample', 'Change the sample rate after all other steps. When raising the rate, choose a smooth (band-limited) or linear fill. When reducing the rate, a low-pass filter runs first to limit aliasing.')}
      </div>
      {#if preproc.resampleEnabled}
        <div style="display:flex;align-items:center;gap:6px">
          <input type="number" bind:value={preproc.targetFs} onchange={touched} min="1" step="1"
                 placeholder={fs ? `now ${+fs.toFixed(1)}` : 'rate'}
                 style="width:80px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">Hz</span>
        </div>
        {#if !preproc.targetFs}
          <div class="detect-note">Type the new sample rate and press Enter.</div>
        {:else if fs && preproc.targetFs < fs}
          <!-- Same 0.4 x rate as anti_alias_cutoff in the backend. -->
          <div class="detect-note">
            Low-passed at {+(0.4 * preproc.targetFs).toFixed(2)} Hz first, so content above
            the new Nyquist ({+(preproc.targetFs / 2).toFixed(2)} Hz) is removed rather
            than folded into the band.
          </div>
        {:else if fs && preproc.targetFs > fs}
          <select bind:value={preproc.resampleMethod} onchange={touched}
                  aria-label="Upsampling method" style="width:100%;font-size:12px">
            <option value="sinc">Smooth (band-limited)</option>
            <option value="linear">Linear</option>
          </select>
          <div class="detect-note">
            {preproc.resampleMethod === 'linear' || unevenTimes
              ? `${preproc.resampleMethod !== 'linear'
                  ? 'These timestamps are unevenly spaced, so straight lines are used: the smooth method needs even spacing. ' : ''}Straight lines between samples. Lowers high-frequency amplitudes and adds false content above ${+(fs / 2).toFixed(2)} Hz.`
              : `Smooth curve through your samples. It adds no information above ${+(fs / 2).toFixed(2)} Hz, and can ring at sharp steps or spikes.`}
          </div>
        {/if}
      {/if}
    </div>

    <!-- Detrend — before the filters, so a DC offset or drift can't make a
         high-pass ring at the edges of the record. -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <input type="checkbox" id="dt-en" bind:checked={preproc.detrendEnabled} onchange={() => toggled(preproc.detrendOrder)} />
        <label for="dt-en" style="margin:0;font-size:12px;color:var(--text-secondary)">Detrend</label>
        {@render help('dt', 'Detrend', 'Remove a constant offset or a slow trend. Choose mean removal for an offset or linear detrending for a steady drift.')}
      </div>
      {#if preproc.detrendEnabled}
        <select bind:value={preproc.detrendOrder} onchange={touched}
                style="width:100%;font-size:12px">
          <option value={null} disabled>choose…</option>
          <option value={0}>Remove mean (DC)</option>
          <option value={1}>Remove linear trend</option>
          <option value={2}>Remove quadratic trend</option>
          <option value={3}>Remove cubic trend</option>
        </select>
      {/if}
    </div>

    <!-- High-pass -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <input type="checkbox" id="hp-en" bind:checked={preproc.hpEnabled} onchange={() => toggled(preproc.hpCutoff)} />
        <label for="hp-en" style="margin:0;font-size:12px;color:var(--text-secondary)">High-pass filter</label>
        {@render help('hp', 'High-pass filter', 'Reduce frequencies below the cutoff, such as slow sensor drift.')}
      </div>
      {#if preproc.hpEnabled}
        <select aria-label="High-pass design" bind:value={preproc.hpMode} onchange={touched}
                style="width:100%;font-size:11px;padding:3px 5px;margin-bottom:5px">
          <option value="cutoff">Cutoff and order</option>
          <option value="target">Attenuation target</option>
        </select>
      {/if}
      {#if preproc.hpEnabled && preproc.hpMode === 'target'}
        <TargetFields values={preproc} keys={keysFor('hp')} idPrefix="hp-" zeroPhase={preproc.zeroPhase} onchange={touched} />
        <DesignReadout spec={preprocSpec(preproc, 'hp')} {fs} />
        {#if resampleCuts(preproc.hpPass)}
          <div class="detect-note">Resampling low-passes at {+(0.4 * preproc.targetFs).toFixed(2)} Hz, which removes part of this passband.</div>
        {/if}
      {:else if preproc.hpEnabled}
        <div style="display:flex;align-items:center;gap:6px">
          <input type="number" bind:value={preproc.hpCutoff} onchange={touched}
                 min="0.01" step="1" placeholder="cutoff" style="width:72px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">Hz</span>
          <select bind:value={preproc.hpOrder} onchange={touched}
                  style="margin-left:auto;font-size:11px;padding:3px 5px" title="Filter order">
            {#each ORDERS as o}<option value={o}>order {o}</option>{/each}
          </select>
        </div>
      {/if}
    </div>

    <!-- Low-pass -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <input type="checkbox" id="lp-en" bind:checked={preproc.lpEnabled} onchange={() => toggled(preproc.lpCutoff)} />
        <label for="lp-en" style="margin:0;font-size:12px;color:var(--text-secondary)">Low-pass filter</label>
        {@render help('lp', 'Low-pass filter', 'Reduce frequencies above the cutoff to suppress high-frequency noise.')}
      </div>
      {#if preproc.lpEnabled}
        <select aria-label="Low-pass design" bind:value={preproc.lpMode} onchange={touched}
                style="width:100%;font-size:11px;padding:3px 5px;margin-bottom:5px">
          <option value="cutoff">Cutoff and order</option>
          <option value="target">Attenuation target</option>
        </select>
      {/if}
      {#if preproc.lpEnabled && preproc.lpMode === 'target'}
        <TargetFields values={preproc} keys={keysFor('lp')} idPrefix="lp-" zeroPhase={preproc.zeroPhase} onchange={touched} />
        <DesignReadout spec={preprocSpec(preproc, 'lp')} {fs} />
        {#if resampleCuts(preproc.lpPass)}
          <div class="detect-note">Resampling low-passes at {+(0.4 * preproc.targetFs).toFixed(2)} Hz, which removes part of this passband.</div>
        {/if}
      {:else if preproc.lpEnabled}
        <div style="display:flex;align-items:center;gap:6px">
          <input type="number" bind:value={preproc.lpCutoff} onchange={touched}
                 min="0.01" step="1" placeholder="cutoff" style="width:72px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">Hz</span>
          <select bind:value={preproc.lpOrder} onchange={touched}
                  style="margin-left:auto;font-size:11px;padding:3px 5px" title="Filter order">
            {#each ORDERS as o}<option value={o}>order {o}</option>{/each}
          </select>
        </div>
      {/if}
    </div>

    <!-- Notch — mains hum is 50 Hz here, 60 Hz in the Americas. -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <input type="checkbox" id="notch-en" bind:checked={preproc.notchEnabled} onchange={() => toggled(preproc.notchFreq)} />
        <label for="notch-en" style="margin:0;font-size:12px;color:var(--text-secondary)">Notch</label>
        {@render help('notch', 'Notch', 'Reduce a narrow band around one frequency, such as 50 or 60 Hz mains hum. Higher Q makes the band narrower.')}
      </div>
      {#if preproc.notchEnabled}
        <div style="display:flex;align-items:center;gap:6px">
          <input type="number" bind:value={preproc.notchFreq} onchange={touched}
                 min="0.01" step="1" placeholder="e.g. 50" style="width:72px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">Hz</span>
          <input type="number" bind:value={preproc.notchQ} onchange={touched}
                 min="1" step="1" style="width:56px;font-size:12px;margin-left:auto"
                 title="Q — higher is a narrower notch" />
          <span style="color:var(--text-muted);font-size:11px">Q</span>
        </div>
      {/if}
    </div>

    <!-- Filtering mode, shared by every filter above -->
    <div>
      <div class="checkbox-row" style="margin-bottom:3px">
        <input type="checkbox" id="zp-en" bind:checked={preproc.zeroPhase} onchange={touched} />
        <label for="zp-en" style="margin:0;font-size:12px;color:var(--text-secondary)">
          Zero-phase (filtfilt)
        </label>
        {@render help('zp', 'Zero-phase filtering', 'Filter forward and backward to avoid shifting peaks in time. This doubles the filter order and can affect both ends of the signal.')}
      </div>
      <div style="font-size:10.5px;color:var(--text-muted);line-height:1.4">
        {#if preproc.zeroPhase}
          No phase distortion or time shift — right for offline analysis.
          {#if noted !== null}
            Applied twice, so the effective order is {noted * effOrder}
            and −3 dB sits inside the cutoff.
          {/if}
        {:else}
          Causal (single pass) — matches real-time behaviour, but delays the
          signal and distorts phase.
        {/if}
      </div>
    </div>

    <!-- Integrate / differentiate -->
    <div>
      <div class="checkbox-row" style="margin-bottom:5px">
        <input type="checkbox" id="cal-en" bind:checked={preproc.calculusEnabled} onchange={() => toggled(preproc.calculusOrder)} />
        <label for="cal-en" style="margin:0;font-size:12px;color:var(--text-secondary)">Integrate / differentiate</label>
        {@render help('cal', 'Integrate or differentiate', 'Integrate acceleration to get velocity, or differentiate velocity to get acceleration. Integration can amplify drift and differentiation can amplify noise.')}
      </div>
      {#if preproc.calculusEnabled}
        <select bind:value={preproc.calculusOrder} onchange={touched}
                style="width:100%;font-size:12px;margin-bottom:5px">
          <option value={null} disabled>choose…</option>
          <option value={-1}>Integrate once (accel → velocity)</option>
          <option value={-2}>Integrate twice (accel → displacement)</option>
          <option value={1}>Differentiate once (displ → velocity)</option>
          <option value={2}>Differentiate twice (displ → accel)</option>
        </select>
        <div style="display:flex;align-items:center;gap:6px;margin-bottom:4px">
          <span style="color:var(--text-muted);font-size:11px;width:26px">hp</span>
          <input type="number" bind:value={preproc.calculusHp} onchange={touched}
                 min="0" step="0.1" placeholder="off" style="width:70px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">Hz</span>
        </div>
        <div style="display:flex;align-items:center;gap:6px">
          <span style="color:var(--text-muted);font-size:11px;width:26px">lp</span>
          <input type="number" bind:value={preproc.calculusLp} onchange={touched}
                 min="0" step="1" placeholder="off" style="width:70px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">Hz</span>
        </div>
        <div style="display:flex;align-items:center;gap:6px;margin-top:4px">
          <span style="color:var(--text-muted);font-size:11px;width:26px">taper</span>
          <input type="number" bind:value={preproc.calculusTaper} onchange={touched}
                 min="0" max="0.2" step="0.005" style="width:70px;font-size:12px" />
          <span style="color:var(--text-muted);font-size:11px">of each end</span>
        </div>
        {#if preproc.calculusOrder}
        <div class="detect-note" style="margin-top:4px">
          {#if preproc.calculusOrder < 0}
            Dividing by ω grows without bound towards DC, so drift just above
            zero is amplified enormously — set hp below your lowest frequency of
            interest and above the drift. It matters more for twice, not less.
          {:else}
            Multiplying by ω amplifies the high end, so flat measurement noise
            comes out tilted upward. Set lp below where noise takes over.
          {/if}
          Done in the frequency domain, which assumes the record repeats. It does
          not, so the join between last sample and first lands at the edges — they
          are the least trustworthy part of the result whatever you do.
          {#if Math.abs(preproc.calculusOrder) > 1 && preproc.calculusOrder < 0}
            A taper makes double integration <em>worse</em>: its own ramp is a slow,
            low-frequency shape and 1/ω² amplifies exactly that. Measured 1.4% → 4.2%
            in the interior. Leave it at 0 and trim the ends instead.
          {:else}
            A taper (try 0.01) cleans the interior — measured 0.2% → 0.0% — by
            flattening the tapered samples outright. Worth it if you will discard
            the ends anyway.
          {/if}
        </div>
        {/if}
      {/if}
    </div>

  </div>
  </fieldset>
{/if}

<style>
  .chain-actions { display:flex; gap:4px; padding:0 12px 6px; }
  .chain-actions button { flex:1; padding:5px 3px; }
  .chain-actions [aria-pressed=true], .bypass-note { color:var(--warning); }
  .bypass-note { font-size:12px; padding:0 12px 6px; }
  fieldset:disabled { opacity:.55; }
  .help-dot { margin-left: auto; flex: 0 0 16px; height: 16px; font-size: 11px; }
  [role="tooltip"] {
    position: fixed;
    z-index: 1000;
    width: min(240px, calc(100vw - 16px));
    padding: 9px 11px;
    background: var(--bg-raised);
    color: var(--text-primary);
    border: 1px solid var(--border-light);
    border-radius: 7px;
    box-shadow: 0 4px 16px #0003;
    font-size: 12px;
    line-height: 1.5;
    pointer-events: none;
  }
</style>
