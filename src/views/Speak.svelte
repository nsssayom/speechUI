<script lang="ts">
  import { onDestroy } from 'svelte';
  import { app, type Take } from '../lib/app.svelte';
  import { check, say, sendJSON } from '../lib/api';
  import { StreamPlayer } from '../lib/audio.svelte';
  import { apiFetch } from '../lib/http';
  import { buildRequest, canStream, curlFor, FORMATS, groupVoices, languagesFor, PARAMS, refSecsFor, styleBlocked, tooLong, voiceLabel, type SavedVoice, type VoiceKind } from '../lib/speech';
  import { clock } from '../lib/transcript';
  import { secs } from '../lib/util';
  import ClipInput from '../components/ClipInput.svelte';
  import CodeView from '../components/CodeView.svelte';
  import Icon from '../components/Icon.svelte';
  import Takes from '../components/Takes.svelte';
  import Wave from '../components/Wave.svelte';

  const KINDS: { id: VoiceKind; label: string }[] = [
    { id: 'builtin', label: 'Built-in' }, { id: 'saved', label: 'Saved' }, { id: 'describe', label: 'Describe' }, { id: 'clone', label: 'Clone' },
  ];
  const f = app.form;

  let busy = $state(false);
  let error = $state('');
  let elapsed = $state(0);
  let player = $state<StreamPlayer | null>(null);
  let current = $state<{ url: string; blob: Blob; name: string; voice: string; ms: number; streamed: boolean; mime: string } | null>(null);
  let showCode = $state(false);
  let saving = $state(false);
  let saveName = $state('');
  let consent = $state(false);
  let ctrl: AbortController | null = null;
  let timer: ReturnType<typeof setInterval> | null = null;

  const voices = $derived(app.voices[f.model] ?? []);
  const groups = $derived(groupVoices(voices));
  const savedVoice = $derived(app.saved.find((v) => v.id === f.saved) ?? null);
  const over = $derived(f.text.length > app.limits.max_chars);
  const request = $derived.by(() => { try { return buildRequest(f, app.limits.max_chars); } catch { return null; } });
  const code = $derived(request ? curlFor(request, app.apiBase, f.kind === 'saved' ? savedVoice : null) : '');
  const tuned = $derived(PARAMS.filter((p) => f.params[p.key] != null).length);
  const languages = $derived(languagesFor(f.model));
  const noStyle = $derived(styleBlocked(f));

  $effect(() => { if (f.model) void app.loadVoices(f.model); });
  $effect(() => { if (f.language && !languages.some(([id]) => id === f.language)) f.language = ''; });
  onDestroy(() => { stop(); if (current) URL.revokeObjectURL(current.url); });

  function voiceName(): string {
    if (f.kind === 'builtin') return f.voice ? voiceLabel(f.voice) : 'Default voice';
    if (f.kind === 'saved') return savedVoice?.name ?? 'Saved voice';
    if (f.kind === 'describe') return 'Described voice';
    return `Cloned from ${f.clip?.name ?? 'a clip'}`;
  }

  async function speak() {
    if (busy) return;
    let req: Record<string, unknown>;
    try { req = buildRequest(f, app.limits.max_chars); } catch (e) { error = (e as Error).message; return; }
    if (f.kind === 'saved' && savedVoice?.type === 'clone' && tooLong(savedVoice.secs, f.model, app.limits.max_secs)) {
      error = `“${savedVoice.name}” clones from ${Math.round(savedVoice.secs)} s; ${f.model} works from at most ${refSecsFor(f.model, app.limits.max_secs)} s and would loop or skip words. Shorten it on the Voices page.`;
      return;
    }
    error = '';
    stop();                                       // a take still playing is not the one being made
    if (current) { URL.revokeObjectURL(current.url); current = null; }   // nor is it shown as if it were: until this one arrives
    busy = true;
    const t0 = Date.now();
    elapsed = 0;
    timer = setInterval(() => (elapsed = (Date.now() - t0) / 1000), 200);
    ctrl = new AbortController();
    const p = req.stream ? new StreamPlayer() : null;        // made inside the tap: iOS plays only what a tap started
    player = p;
    const voice = voiceName();
    try {
      const res = await check(await apiFetch(app.proxy('v1/audio/speech'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req), signal: ctrl.signal,
      }));
      const fmt = FORMATS.find((x) => x.id === f.format) ?? FORMATS[0];
      let blob: Blob;
      if (p) {
        const wav = await p.play(res);
        p.finish();
        blob = new Blob([wav as BlobPart], { type: 'audio/wav' });
      } else {
        blob = await res.blob();
      }
      const ms = Date.now() - t0;
      current = { url: URL.createObjectURL(blob), blob, name: `speech.${fmt.ext}`, voice, ms, streamed: !!p, mime: blob.type || fmt.mime };
      if (app.history) await app.loadTakes();
      else {
        const local: Take = { id: Date.now(), t: Date.now(), endpoint: app.endpoint, model: f.model, voice, text: f.text.slice(0, 300), chars: f.text.length,
                              format: fmt.id, mime: fmt.mime, ms, secs: null, bytes: blob.size, url: URL.createObjectURL(blob) };
        app.takes = [local, ...app.takes].slice(0, 30);
      }
    } catch (e) {
      p?.stop();
      if (!(e instanceof DOMException && e.name === 'AbortError')) error = say(e);
    } finally {
      busy = false;
      ctrl = null;
      if (timer) clearInterval(timer);
    }
  }

  function stop() {
    ctrl?.abort();
    player?.stop();
    player = null;
  }

  function pickKind(k: VoiceKind) {
    f.kind = k;
    saving = false;
    if (k === 'saved' && !app.saved.some((v) => v.id === f.saved)) f.saved = app.saved[0]?.id ?? '';
  }

  function keydown(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void speak(); }
  }

  function setParam(key: (typeof PARAMS)[number]['key'], v: number | null) {
    const next = { ...f.params };
    if (v == null) delete next[key];
    else next[key] = v;
    f.params = next;
  }

  async function saveVoice() {
    const name = saveName.trim();
    if (!name) { error = 'Name the voice to save it.'; return; }
    const body = f.kind === 'clone'
      ? { type: 'clone', name, sample: f.clip?.b64, transcript: f.transcript, prompt: f.style, language: f.language, consent }
      : { type: 'design', name, prompt: f.describe, language: f.language };
    try {
      const v = await sendJSON<SavedVoice>('/api/voices', 'POST', body);
      await app.loadSaved();
      f.kind = 'saved';
      f.saved = v.id;
      f.style = '';                                // a clone's style went into the saved voice
      saving = false;
      saveName = '';
      consent = false;
      app.toast(`Saved “${v.name}”.`);
    } catch (e) {
      error = say(e);
    }
  }
  const canSave = $derived(f.kind === 'describe' ? !!f.describe.trim() : f.kind === 'clone' ? !!f.clip && !!f.transcript.trim() : false);
</script>

<div class="speak">
  <section class="compose sheet" aria-label="Text">
    <label class="sr" for="say">Text to speak</label>
    <textarea id="say" bind:value={f.text} onkeydown={keydown} placeholder="Type or paste what should be said." rows="8" spellcheck="true"></textarea>
    <div class="bar">
      <span class="num count" class:over>{f.text.length.toLocaleString()} / {app.limits.max_chars.toLocaleString()}</span>
      <span class="grow"></span>
      {#if busy}
        <span class="muted num status" role="status">
          {#if player?.playing || (player && player.received)}Playing as it is made · {clock(player.received)}{:else}Making it… {Math.floor(elapsed)} s{/if}
        </span>
        <button class="btn" onclick={stop}><Icon name="stop" size={13} />Stop</button>
      {:else}
        <button class="btn primary" onclick={speak} disabled={!app.tts.length} title="Speak (⌘↵)" aria-keyshortcuts="Meta+Enter Control+Enter"><Icon name="speak" size={17} />Speak</button>
      {/if}
    </div>
    {#if error}<p class="err pad" role="alert">{error}</p>{/if}
    {#if app.status === 'ok' && !app.tts.length}<p class="err pad">This endpoint has no speech model.</p>{/if}
    {#if app.status === 'bad'}<p class="err pad">{app.statusText}</p>{/if}

    {#if current}
      <div class="now">
        {#if current.mime === 'audio/pcm'}
          <p class="muted">Raw PCM (16-bit, mono, no header): download it to use it.</p>
        {:else}
          <Wave src={current.url} blob={current.blob} size="lg" bars={110} autoplay={!current.streamed} label="the new take, {current.voice}" />
        {/if}
        <div class="meta">
          <span class="who">{current.voice}</span>
          <span class="muted num">made in {secs(current.ms)}{current.streamed ? ', played as it was made' : ''}</span>
          <span class="grow"></span>
          <a class="btn sm" href={current.url} download={current.name}><Icon name="download" size={14} />Download</a>
        </div>
      </div>
    {/if}
  </section>

  <aside class="settings" aria-label="Voice and settings">
    <div class="seg" role="radiogroup" aria-label="Voice">
      {#each KINDS as k (k.id)}
        <button role="radio" aria-checked={f.kind === k.id} class:on={f.kind === k.id} onclick={() => pickKind(k.id)}>{k.label}</button>
      {/each}
    </div>

    {#if f.kind === 'builtin'}
      <label class="field"><span class="label">Voice</span>
        {#if groups.length}
          <select class="input" bind:value={f.voice}>
            {#each groups as g (g.label)}
              <optgroup label={g.label}>{#each g.voices as v (v)}<option value={v}>{voiceLabel(v)}</option>{/each}</optgroup>
            {/each}
          </select>
        {:else}
          <input class="input" bind:value={f.voice} placeholder="The model's default" autocapitalize="none" spellcheck="false" />
        {/if}
      </label>
    {:else if f.kind === 'saved'}
      {#if !app.history}
        <p class="muted small">Saved voices need the server's database.</p>
      {:else if !app.saved.length}
        <p class="muted small">No saved voices yet. Clone or describe one here and save it, or go to <a class="link" href="#/voices">Voices</a>.</p>
      {:else}
        <div class="list" role="radiogroup" aria-label="Saved voices">
          {#each app.saved as v (v.id)}
            <button role="radio" aria-checked={f.saved === v.id} class:on={f.saved === v.id} onclick={() => (f.saved = v.id)}>
              <span class="n">{v.name}</span><span class="muted">{v.type === 'clone' ? `cloned · ${v.secs.toFixed(0)} s${tooLong(v.secs, f.model, app.limits.max_secs) ? ' · too long' : ''}` : 'designed'}</span>
            </button>
          {/each}
        </div>
      {/if}
    {:else if f.kind === 'describe'}
      <label class="field"><span class="label">Describe the voice</span>
        <textarea class="input" rows="3" bind:value={f.describe} placeholder="A warm, low female voice, unhurried, slightly amused"></textarea>
      </label>
    {:else}
      <ClipInput bind:clip={f.clip} bind:transcript={f.transcript} maxSecs={refSecsFor(f.model, app.limits.max_secs)} />
    {/if}

    {#if (f.kind === 'describe' || f.kind === 'clone') && app.history}
      {#if saving}
        <div class="save">
          <label class="field"><span class="label">Name</span>
            <input class="input" bind:value={saveName} placeholder="Whose voice, or what it is for" maxlength="60" />
          </label>
          {#if f.kind === 'clone'}
            <label class="check"><input type="checkbox" bind:checked={consent} /><span>The person in this clip agreed to having their voice cloned.</span></label>
          {/if}
          <div class="row">
            <button class="btn sm quiet" onclick={() => (saving = false)}>Cancel</button>
            <button class="btn sm primary" onclick={saveVoice} disabled={!saveName.trim() || (f.kind === 'clone' && !consent)}>Save voice</button>
          </div>
        </div>
      {:else}
        <button class="btn sm save-btn" onclick={() => (saving = true)} disabled={!canSave}><Icon name="plus" size={14} />Save as a voice</button>
      {/if}
    {/if}

    {#if f.kind !== 'describe'}
      {#if noStyle}
        <p class="muted small">This model's preset voices have a fixed delivery. To choose a style, <button class="link" onclick={() => pickKind('describe')}>describe a voice</button>.</p>
      {:else}
        <label class="field"><span class="label">Style <em>optional: how to say it</em></span>
          <input class="input" bind:value={f.style} placeholder="Cheerful, a little faster" />
        </label>
      {/if}
    {/if}

    <div class="two">
      {#if app.tts.length > 1}
        <label class="field"><span class="label">Model</span>
          <select class="input" bind:value={f.model}>
            {#each app.tts as m (m)}<option value={m}>{m}</option>{/each}
          </select>
        </label>
      {:else}
        <div class="field"><span class="label">Model</span><span class="fixed">{f.model || 'none'}</span></div>
      {/if}
      <label class="field"><span class="label">Language</span>
        <select class="input" bind:value={f.language}>
          {#each languages as [id, label] (id)}<option value={id}>{label}</option>{/each}
        </select>
      </label>
    </div>
    <div class="two">
      <label class="field"><span class="label">Format</span>
        <select class="input" bind:value={f.format}>
          {#each FORMATS as x (x.id)}<option value={x.id}>{x.label}</option>{/each}
        </select>
      </label>
      <label class="check stream" title="Starts playing within a second or two. Only WAV can be played as it arrives.">
        <input type="checkbox" bind:checked={f.stream} disabled={!canStream(f)} />
        <span>Play while it is made{#if !canStream(f)}<em class="muted">WAV only</em>{/if}</span>
      </label>
    </div>

    <details>
      <summary><Icon name="sliders" size={15} />Fine-tuning{#if tuned}<span class="muted set">{tuned} set</span>{/if}</summary>
      <p class="muted small">Unset means the model's own default; a model without a setting ignores it.</p>
      {#each PARAMS as p (p.key)}
        {@const v = f.params[p.key]}
        <div class="param" title={p.hint}>
          <div class="label">{p.label}
            <span class="end num" class:muted={v == null}>{v ?? 'default'}</span>
            {#if v != null}<button class="reset" aria-label="Reset {p.label}" onclick={() => setParam(p.key, null)}><Icon name="x" size={12} /></button>{/if}
          </div>
          <input type="range" min={p.min} max={p.max} step={p.step} value={v ?? p.start} aria-label={p.label}
                 oninput={(e) => setParam(p.key, Number(e.currentTarget.value))} />
        </div>
      {/each}
      {#if tuned}<button class="btn sm quiet" onclick={() => (f.params = {})}>Reset all</button>{/if}
    </details>

    <button class="btn sm quiet code-btn" onclick={() => (showCode = !showCode)} aria-expanded={showCode}><Icon name="braces" size={15} />{showCode ? 'Hide' : 'Show'} the API call</button>
    {#if showCode}
      {#if code}
        <CodeView {code} note={f.kind === 'saved' ? 'A saved voice lives in this app; the API gets the clip and its words instead.' : ''} />
      {:else}
        <p class="muted small">Fill in the text and voice to see the call.</p>
      {/if}
    {/if}
  </aside>

  <div class="history"><Takes /></div>
</div>

<style>
  .speak {
    display: grid; gap: 24px 32px; padding: 24px; margin: 0 auto; max-width: 1120px;
    grid-template-columns: minmax(0, 1fr) 320px; grid-template-areas: 'compose settings' 'history settings'; align-items: start;
  }
  .compose { grid-area: compose; display: flex; flex-direction: column; }
  .settings {
    grid-area: settings; padding: 0 0 8px 28px; border-left: 1px solid var(--line); display: flex; flex-direction: column; gap: 16px;
    position: sticky; top: 78px; max-height: calc(100dvh - 96px); overflow: auto;
  }
  .history { grid-area: history; }
  textarea#say { padding: 20px 22px 8px; font: 18px/1.6 var(--script); min-height: 190px; resize: vertical; }
  .bar { display: flex; align-items: center; gap: 10px; padding: 8px 12px 12px 22px; }
  .count { font-size: 12.5px; color: var(--ink-3); }
  .count.over { color: var(--bad); font-weight: 600; }
  .status { font-size: 13px; }
  .pad { padding: 0 22px 12px; }
  .now { border-top: 1px solid var(--line); padding: 16px 18px 14px; display: flex; flex-direction: column; gap: 10px; }
  .now p { margin: 0; font-size: 13px; }
  .meta { display: flex; align-items: center; gap: 8px; font-size: 12.5px; flex-wrap: wrap; }
  .who { font-weight: 600; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: end; }
  .stream { font-size: 13px; padding-bottom: 8px; }
  .stream em { font-style: normal; margin-left: 6px; }
  .small { font-size: 12.5px; margin: 0; }
  .link { color: var(--accent-text); text-decoration: underline; text-underline-offset: 2px; font-size: inherit; }
  .fixed { font-size: 14px; padding: 9px 0; }
  .list { display: flex; flex-direction: column; max-height: 240px; overflow: auto; border-top: 1px solid var(--line); }
  .list button { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 9px 10px 9px 12px; border-bottom: 1px solid var(--line); font-size: 14px; text-align: left; border-left: 3px solid transparent; }
  .list button:hover { background: var(--sunken); }
  .list button.on { border-left-color: var(--accent); background: var(--accent-soft); }
  .list .n { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .list .muted { font-size: 12px; flex: none; }
  .save { display: flex; flex-direction: column; gap: 10px; padding: 12px; border-radius: var(--r-sm); background: var(--sunken); }
  .save .row { display: flex; justify-content: flex-end; gap: 6px; }
  .save-btn { align-self: flex-start; }
  details { border-top: 1px solid var(--line); padding-top: 12px; display: flex; flex-direction: column; gap: 10px; }
  summary { display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13.5px; font-weight: 600; list-style: none; color: var(--ink-2); }
  summary::-webkit-details-marker { display: none; }
  summary .set { font-weight: 400; font-size: 12.5px; }
  details[open] > summary { margin-bottom: 8px; }
  details > :not(summary) { margin-bottom: 10px; }
  .param .label { margin-bottom: 2px; }
  .reset { color: var(--ink-3); display: inline-grid; place-items: center; width: 24px; height: 24px; border-radius: 5px; }
  .reset:hover { color: var(--ink); background: var(--sunken); }
  .param input { width: 100%; }
  .code-btn { align-self: flex-start; margin-left: -10px; }
  @media (max-width: 860px) {
    .speak { grid-template-columns: minmax(0, 1fr); grid-template-areas: 'compose' 'settings' 'history'; padding: 12px 12px calc(84px + env(safe-area-inset-bottom)); gap: 24px; }
    .settings { position: static; max-height: none; padding: 0; border-left: 0; }
    textarea#say { min-height: 150px; font-size: 17px; padding: 16px 16px 8px; }
    .bar { padding-left: 16px; }
  }
</style>
