<script lang="ts">
  import { onDestroy } from 'svelte';
  import { app, type TranscriptRow } from '../lib/app.svelte';
  import { check, getJSON, say, sendJSON } from '../lib/api';
  import { Recorder } from '../lib/audio.svelte';
  import { apiFetch } from '../lib/http';
  import { heardLanguagesFor } from '../lib/speech';
  import { clock, EXPORTS, exportAs, readResult, type ExportId, type Transcription } from '../lib/transcript';
  import { ago, bytes, copyText, saveFile, secs } from '../lib/util';
  import CodeView from '../components/CodeView.svelte';
  import Icon from '../components/Icon.svelte';

  const FORMATS = [
    { id: 'json', label: 'JSON' }, { id: 'verbose_json', label: 'JSON with segments' }, { id: 'text', label: 'Text' },
    { id: 'srt', label: 'SRT' }, { id: 'vtt', label: 'WebVTT' },
  ];
  const t = app.tform;
  const languages = $derived(heardLanguagesFor(t.model));
  // a remembered choice the model does not know (or an old code for a model that takes names) goes back to detecting it
  $effect(() => { if (t.language && !languages.some(([id]) => id === t.language)) t.language = ''; });
  const rec = new Recorder();

  let file = $state<{ blob: Blob; name: string; url: string } | null>(null);
  let duration = $state(0);
  let busy = $state(false);
  let elapsed = $state(0);
  let error = $state('');
  let result = $state<Transcription | null>(null);
  let meta = $state<{ name: string; model: string; ms: number } | null>(null);
  let over = $state(false);
  let showCode = $state(false);
  let q = $state('');
  let fileEl: HTMLInputElement | undefined = $state();
  let player: HTMLAudioElement | undefined = $state();
  let ctrl: AbortController | null = null;
  let timer: ReturnType<typeof setInterval> | null = null;
  let qTimer: ReturnType<typeof setTimeout> | null = null;

  const code = $derived.by(() => {
    if (!t.model) return '';
    const lines = [`curl ${app.apiBase.replace(/\/$/, '')}/audio/transcriptions`, `  -H "Authorization: Bearer $API_KEY"`,
                   `  -F file=@"${(file?.name ?? 'audio.m4a').replace(/"/g, '')}"`, `  -F model=${t.model}`];
    if (t.language) lines.push(`  -F language=${t.language}`);
    if (t.prompt.trim()) lines.push(`  -F prompt='${t.prompt.trim().replace(/'/g, "'\\''")}'`);
    if (t.temperature != null) lines.push(`  -F temperature=${t.temperature}`);
    lines.push(`  -F response_format=${t.words ? 'verbose_json' : t.format}`);
    if (t.words) lines.push('  -F "timestamp_granularities[]=word"', '  -F "timestamp_granularities[]=segment"');
    return lines.join(' \\\n');
  });

  onDestroy(() => { if (rec.recording) rec.cancel(); stop(); if (file) URL.revokeObjectURL(file.url); });

  function setFile(blob: Blob, name: string) {
    error = '';
    if (blob.size > app.limits.max_upload) {
      error = `That file is ${bytes(blob.size)}; the limit is ${bytes(app.limits.max_upload)}. Cut it into parts or use a compressed format.`;
      return;
    }
    if (file) URL.revokeObjectURL(file.url);
    file = { blob, name, url: URL.createObjectURL(blob) };
    duration = 0;
  }
  function pick(e: Event) {
    const el = e.currentTarget as HTMLInputElement;
    const f = el.files?.[0];
    el.value = '';
    if (f) setFile(f, f.name);
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    over = false;
    const f = e.dataTransfer?.files?.[0];
    if (f) setFile(f, f.name);
  }
  async function record() {
    error = '';
    try {
      await rec.start();
    } catch (e) {
      error = say(e);
    }
  }
  async function stopRec() {
    const blob = await rec.stop();
    const d = new Date();
    if (blob.size) setFile(blob, `Recording ${d.toLocaleDateString()} ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.${rec.type.ext}`);
  }

  async function transcribe() {
    if (!file || busy) return;
    if (!t.model) { error = 'This endpoint has no transcription model.'; return; }
    error = '';
    busy = true;
    const t0 = Date.now();
    elapsed = 0;
    timer = setInterval(() => (elapsed = (Date.now() - t0) / 1000), 200);
    ctrl = new AbortController();
    const fd = new FormData();
    fd.append('file', file.blob, file.name);
    fd.append('model', t.model);
    if (t.language) fd.append('language', t.language);
    if (t.prompt.trim()) fd.append('prompt', t.prompt.trim());
    if (t.temperature != null) fd.append('temperature', String(t.temperature));
    fd.append('response_format', t.words ? 'verbose_json' : t.format);
    if (t.words) {
      fd.append('timestamp_granularities[]', 'word');
      fd.append('timestamp_granularities[]', 'segment');
      fd.append('word_timestamps', 'true');
    }
    try {
      const res = await check(await apiFetch(app.proxy('v1/audio/transcriptions'), { method: 'POST', body: fd, signal: ctrl.signal }));
      result = readResult(await res.text(), res.headers.get('content-type') ?? '');
      meta = { name: file.name, model: t.model, ms: Date.now() - t0 };
      void app.loadTranscripts(q.trim());
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) error = say(e);
    } finally {
      busy = false;
      ctrl = null;
      if (timer) clearInterval(timer);
    }
  }
  function stop() {
    ctrl?.abort();
  }

  async function open(row: TranscriptRow) {
    try {
      const full = await getJSON<{ result: unknown; name: string; model: string; ms: number }>(`/api/transcripts/${row.id}`);
      result = readResult(typeof full.result === 'string' ? full.result : JSON.stringify(full.result), 'application/json');
      meta = { name: full.name, model: full.model, ms: full.ms };
      scrollTo({ top: 0, behavior: 'smooth' });
    } catch (e) {
      app.toast(say(e));
    }
  }
  async function remove(row: TranscriptRow) {
    try {
      await sendJSON(`/api/transcripts/${row.id}`, 'DELETE');
      app.transcripts = app.transcripts.filter((x) => x.id !== row.id);
    } catch (e) {
      app.toast(say(e));
    }
  }
  function search() {
    if (qTimer) clearTimeout(qTimer);
    qTimer = setTimeout(() => void app.loadTranscripts(q.trim()), 250);
  }
  function download(id: ExportId) {
    if (!result) return;
    const ex = EXPORTS.find((x) => x.id === id)!;
    const base = (meta?.name ?? 'transcript').replace(/\.[^.]+$/, '');
    saveFile(exportAs(result, id), `${base}.${id}`, ex.mime);
  }
  function seek(s: number) {
    if (!player || !file || meta?.name !== file.name) return;
    player.currentTime = s;
    void player.play();
  }
</script>

<div class="tx">
  <section class="input card" aria-label="Audio">
    {#if rec.recording}
      <div class="recording" role="status">
        <span class="live"></span><span class="num">{clock(rec.secs)}</span>
        <span class="meter" aria-hidden="true"><span style:transform="scaleX({rec.level})"></span></span>
        <button class="btn primary" onclick={stopRec}><Icon name="stop" size={13} />Stop</button>
      </div>
    {:else if file}
      <div class="file">
        <div class="row">
          <Icon name="wave" />
          <span class="name">{file.name}</span>
          <span class="muted num">{bytes(file.blob.size)}{duration ? ` · ${clock(duration)}` : ''}</span>
          <span class="grow"></span>
          <button class="icon-btn" aria-label="Remove the file" title="Remove" onclick={() => { if (file) URL.revokeObjectURL(file.url); file = null; }}><Icon name="x" size={16} /></button>
        </div>
        <audio bind:this={player} controls src={file.url} preload="metadata" onloadedmetadata={(e) => { const d = e.currentTarget.duration; if (Number.isFinite(d)) duration = d; }}></audio>
      </div>
    {:else}
      <div class="drop" class:over role="region" aria-label="Drop a file here"
           ondragover={(e) => { e.preventDefault(); over = true; }} ondragleave={() => (over = false)} ondrop={drop}>
        <Icon name="upload" size={26} />
        <p>Drop an audio or video file here</p>
        <div class="pick">
          <button class="btn" onclick={() => fileEl?.click()}><Icon name="upload" size={15} />Choose a file</button>
          <button class="btn" onclick={record}><Icon name="mic" size={15} />Record</button>
        </div>
        <p class="muted small">MP3, M4A, WAV, FLAC, OGG, WebM, MP4 · up to {bytes(app.limits.max_upload)}</p>
      </div>
    {/if}
    <input bind:this={fileEl} type="file" accept="audio/*,video/*" hidden onchange={pick} />

    <div class="opts">
      <label class="field"><span class="label">Model</span>
        <select class="input" bind:value={t.model} disabled={app.stt.length < 2}>
          {#each app.stt as m (m)}<option value={m}>{m}</option>{/each}
          {#if !app.stt.length}<option value="">none</option>{/if}
        </select>
      </label>
      <label class="field"><span class="label">Language</span>
        <select class="input" bind:value={t.language}>
          {#each languages as [id, label] (id)}<option value={id}>{id ? label : 'Detect it'}</option>{/each}
        </select>
      </label>
      <label class="field"><span class="label">Ask for</span>
        <select class="input" bind:value={t.format} disabled={t.words}>
          {#each FORMATS as x (x.id)}<option value={x.id}>{x.label}</option>{/each}
        </select>
      </label>
      <label class="field wide"><span class="label">Prompt <em>optional: names, spellings, or text to continue from</em></span>
        <input class="input" bind:value={t.prompt} placeholder="Kubernetes, Siobhan, oMLX" />
      </label>
      <div class="field">
        <span class="label">Temperature <span class="end num" class:muted={t.temperature == null}>{t.temperature ?? 'default'}</span>
          {#if t.temperature != null}<button class="reset" aria-label="Reset temperature" onclick={() => (t.temperature = null)}><Icon name="x" size={12} /></button>{/if}</span>
        <input type="range" min="0" max="1" step="0.05" value={t.temperature ?? 0} aria-label="Temperature" oninput={(e) => (t.temperature = Number(e.currentTarget.value))} />
      </div>
      <label class="check words"><input type="checkbox" bind:checked={t.words} /><span>Word timestamps <em class="muted">(if the model gives them)</em></span></label>
    </div>

    <div class="bar">
      <button class="btn sm quiet" onclick={() => (showCode = !showCode)} aria-expanded={showCode}><Icon name="braces" size={15} />API call</button>
      <span class="grow"></span>
      {#if busy}
        <span class="muted num" role="status">Listening… {Math.floor(elapsed)} s</span>
        <button class="btn" onclick={stop}><Icon name="stop" size={13} />Stop</button>
      {:else}
        <button class="btn primary" onclick={transcribe} disabled={!file || !app.stt.length}><Icon name="transcribe" size={16} />Transcribe</button>
      {/if}
    </div>
    {#if showCode && code}<CodeView {code} />{/if}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if app.status === 'ok' && !app.stt.length}<p class="err">This endpoint has no transcription model.</p>{/if}
  </section>

  {#if result}
    <section class="result card" aria-label="Transcript">
      <div class="rhead">
        <div class="rmeta">
          <span class="who">{meta?.name}</span>
          <span class="muted num">{[result.duration ? clock(result.duration) : '', result.language ?? '', meta?.model, meta?.ms ? `took ${secs(meta.ms)}` : ''].filter(Boolean).join(' · ')}</span>
        </div>
        <button class="btn sm" onclick={async () => app.toast((await copyText(exportAs(result!, 'txt'))) ? 'Copied' : 'Copy failed')}><Icon name="copy" size={14} />Copy</button>
      </div>
      {#if result.segments.length > 1 || result.segments.some((s) => s.speaker)}
        <ol class="segs">
          {#each result.segments as s, i (i)}
            <li>
              <button class="at num" onclick={() => seek(s.start)} title="Play from here">{clock(s.start)}</button>
              <span>{#if s.speaker}<b>{s.speaker}: </b>{/if}{s.text}</span>
            </li>
          {/each}
        </ol>
      {:else}
        <p class="text">{result.text || '(no speech found)'}</p>
      {/if}
      <div class="exports">
        <span class="label">Download</span>
        {#each EXPORTS as x (x.id)}<button class="btn sm" onclick={() => download(x.id)}><Icon name="download" size={13} />{x.label}</button>{/each}
      </div>
    </section>
  {/if}

  {#if app.history}
    <section class="list" aria-label="Earlier transcripts">
      <div class="lhead">
        <h2>Transcripts</h2>
        <label class="find"><Icon name="search" size={15} /><input placeholder="Search" bind:value={q} oninput={search} aria-label="Search transcripts" /></label>
      </div>
      {#if !app.transcripts.length}<p class="muted small">{q ? 'Nothing matches.' : 'What you transcribe is kept here.'}</p>{/if}
      <ul>
        {#each app.transcripts as row (row.id)}
          <li>
            <button class="open" onclick={() => open(row)}>
              <span class="who">{row.name}</span>
              <span class="excerpt">{row.text || '(no speech found)'}</span>
              <span class="muted num small">{[row.secs ? clock(row.secs) : '', row.model, ago(row.t)].filter(Boolean).join(' · ')}</span>
            </button>
            <button class="icon-btn danger" aria-label="Delete" title="Delete" onclick={() => remove(row)}><Icon name="trash" size={16} /></button>
          </li>
        {/each}
      </ul>
    </section>
  {/if}
</div>

<style>
  .tx { max-width: 860px; margin: 0 auto; padding: 20px; display: flex; flex-direction: column; gap: 16px; }
  .input { padding: 14px; display: flex; flex-direction: column; gap: 14px; }
  .drop { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 26px 16px; border: 1.5px dashed var(--line-strong); border-radius: 12px; color: var(--ink-2); text-align: center; transition: border-color 0.15s, background 0.15s; }
  .drop.over { border-color: var(--accent); background: var(--accent-soft); }
  .drop p { margin: 0; font-size: 14px; }
  .pick { display: flex; gap: 8px; margin: 4px 0; }
  .small { font-size: 12.5px; margin: 0; }
  .file { display: flex; flex-direction: column; gap: 6px; }
  .file .row { display: flex; align-items: center; gap: 8px; font-size: 13.5px; }
  .name { font-weight: 550; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .recording { display: flex; align-items: center; gap: 12px; padding: 14px; border-radius: 12px; background: var(--sunken); }
  .live { width: 10px; height: 10px; border-radius: 50%; background: var(--bad); animation: pulse 1s ease-in-out infinite; flex: none; }
  @keyframes pulse { 50% { opacity: 0.35; } }
  .meter { flex: 1; height: 6px; border-radius: 3px; background: var(--line); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--accent); transform-origin: left; transition: transform 0.08s linear; }
  .opts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; align-items: end; }
  .wide { grid-column: 1 / -1; }
  .words { font-size: 13px; padding-bottom: 4px; grid-column: span 2; }
  .words em { font-style: normal; }
  .reset { color: var(--ink-3); display: inline-grid; place-items: center; width: 18px; height: 18px; border-radius: 5px; }
  .bar { display: flex; align-items: center; gap: 10px; }
  .result { padding: 14px 16px; display: flex; flex-direction: column; gap: 12px; }
  .rhead { display: flex; align-items: flex-start; gap: 10px; }
  .rmeta { display: flex; flex-direction: column; flex: 1; min-width: 0; font-size: 12.5px; }
  .who { font-weight: 600; font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .text { margin: 0; white-space: pre-wrap; font-size: 15px; line-height: 1.65; user-select: text; }
  .segs { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; max-height: 480px; overflow: auto; }
  .segs li { display: flex; gap: 12px; font-size: 14.5px; line-height: 1.55; }
  .at { color: var(--accent); font-size: 12.5px; padding-top: 2px; flex: none; min-width: 38px; text-align: left; }
  .exports { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; border-top: 1px solid var(--line); padding-top: 10px; }
  .exports .label { margin-right: 4px; }
  .list { display: flex; flex-direction: column; gap: 10px; }
  .lhead { display: flex; align-items: center; gap: 10px; }
  h2 { font-size: 15px; font-weight: 650; }
  .find { display: flex; align-items: center; gap: 6px; margin-left: auto; color: var(--ink-3); background: var(--sunken); border-radius: 9px; padding: 0 10px; height: 30px; width: min(220px, 50vw); }
  .find input { font-size: 13.5px; }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  ul li { display: flex; align-items: center; gap: 6px; background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 4px 6px 4px 4px; }
  .open { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; text-align: left; padding: 8px 10px; border-radius: 9px; }
  .open:hover { background: var(--sunken); }
  .excerpt { font-size: 13.5px; color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  @media (max-width: 640px) {
    .tx { padding: 12px 12px calc(84px + env(safe-area-inset-bottom)); }
    .opts { grid-template-columns: 1fr 1fr; }
    .opts > :nth-child(3) { grid-column: 1 / -1; }
    .words { grid-column: 1 / -1; }
    .find input { font-size: 16px; }
  }
</style>
