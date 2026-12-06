<script lang="ts">
  import { onDestroy } from 'svelte';
  import { app } from '../lib/app.svelte';
  import { check, say } from '../lib/api';
  import { cloneSample, Recorder } from '../lib/audio.svelte';
  import { apiFetch } from '../lib/http';
  import type { Clip } from '../lib/speech';
  import { toBase64 } from '../lib/wav';
  import Icon from './Icon.svelte';

  let { clip = $bindable(null), transcript = $bindable(''), maxSecs = 30 }: { clip: Clip | null; transcript: string; maxSecs?: number } = $props();

  const rec = new Recorder();
  let busy = $state('');
  let error = $state('');
  let url = $state('');
  let fileEl: HTMLInputElement | undefined = $state();

  // a recording stops by itself at the longest useful length
  $effect(() => { if (rec.recording && rec.secs >= maxSecs) void stopRec(); });
  onDestroy(() => { if (rec.recording) rec.cancel(); if (url) URL.revokeObjectURL(url); });

  async function use(blob: Blob, name: string) {
    error = '';
    busy = 'Preparing the clip…';
    try {
      const s = await cloneSample(blob, maxSecs);
      if (s.secs < app.limits.min_secs) throw new Error(`That is ${s.secs.toFixed(1)} s of sound; use at least ${app.limits.min_secs} s of one person speaking.`);
      if (s.wav.length > app.limits.max_sample) throw new Error('That clip is too large; use a shorter one.');
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(new Blob([s.wav as BlobPart], { type: 'audio/wav' }));
      clip = { b64: toBase64(s.wav), name, secs: s.secs };
      transcript = '';
      if (s.cut) app.toast(`Kept the first ${Math.round(s.secs)} seconds, up to a pause.`);
      await listen(s.wav);
    } catch (e) {
      error = /decod|EncodingError|Unable/i.test(String(e)) ? 'This browser could not read that file as audio.' : say(e);
    } finally {
      busy = '';
    }
  }

  /** What the clip says, written by the transcription model, for the person to check. */
  async function listen(wav: Uint8Array) {
    const model = app.stt[0];
    if (!model) return;
    busy = 'Listening to the clip…';
    const fd = new FormData();
    fd.append('file', new Blob([wav as BlobPart], { type: 'audio/wav' }), 'clip.wav');
    fd.append('model', model);
    try {
      const r = await check(await apiFetch(app.proxy('v1/audio/transcriptions'), { method: 'POST', body: fd, headers: { 'X-Keep': '0' } }));
      const j = await r.json().catch(() => ({}));
      if (!transcript) transcript = String(j.text ?? '').trim();
    } catch (e) {
      error = `Could not transcribe the clip (${say(e)}). Type what it says.`;
    }
  }

  async function startRec() {
    error = '';
    try {
      await rec.start();
    } catch (e) {
      error = say(e);
    }
  }
  async function stopRec() {
    const blob = await rec.stop();
    if (blob.size) await use(blob, 'Recording');
  }
  function pick(e: Event) {
    const el = e.currentTarget as HTMLInputElement;
    const f = el.files?.[0];
    el.value = '';
    if (f) void use(f, f.name);
  }
  function clear() {
    if (url) URL.revokeObjectURL(url);
    url = '';
    clip = null;
    transcript = '';
  }
</script>

<div class="clip">
  {#if rec.recording}
    <div class="recording" role="status">
      <span class="live"></span>
      <span class="num">{Math.floor(rec.secs)} s</span>
      <span class="meter" aria-hidden="true"><span style:transform="scaleX({rec.level})"></span></span>
      <button class="btn sm primary" onclick={stopRec}><Icon name="stop" size={13} />Stop</button>
    </div>
  {:else if clip}
    <div class="have">
      <audio controls src={url} preload="metadata"></audio>
      <div class="row">
        <span class="muted num">{clip.name} · {clip.secs.toFixed(1)} s</span>
        <span class="grow"></span>
        <button class="btn sm quiet" onclick={clear}><Icon name="x" size={14} />Remove</button>
      </div>
    </div>
  {:else}
    <div class="pick">
      <button class="btn" onclick={startRec} disabled={!!busy}><Icon name="mic" size={16} />Record</button>
      <button class="btn" onclick={() => fileEl?.click()} disabled={!!busy}><Icon name="upload" size={16} />Upload</button>
      <input bind:this={fileEl} type="file" accept="audio/*,video/*" hidden onchange={pick} />
    </div>
    <p class="hint muted">{app.limits.min_secs}–{maxSecs} seconds of one person speaking clearly, without music. Quiet at the ends is trimmed.</p>
  {/if}

  {#if busy}<p class="busy muted" role="status"><span class="spin"></span>{busy}</p>{/if}
  {#if error}<p class="err" role="alert">{error}</p>{/if}

  {#if clip}
    <label class="field">
      <span class="label">What the clip says <em>check it: the voice is matched word by word</em></span>
      <textarea class="input" rows="3" bind:value={transcript} placeholder="The exact words spoken in the clip"></textarea>
    </label>
  {/if}
</div>

<style>
  .clip { display: flex; flex-direction: column; gap: 10px; }
  .pick { display: flex; gap: 8px; }
  .pick .btn { flex: 1; }
  .hint { margin: 0; font-size: 12.5px; }
  .recording { display: flex; align-items: center; gap: 10px; padding: 8px 8px 8px 12px; border-radius: 10px; background: var(--sunken); }
  .live { width: 10px; height: 10px; border-radius: 50%; background: var(--bad); animation: pulse 1s ease-in-out infinite; flex: none; }
  @keyframes pulse { 50% { opacity: 0.35; } }
  .meter { flex: 1; height: 6px; border-radius: 3px; background: var(--line); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--accent); transform-origin: left; transition: transform 0.08s linear; }
  .have { display: flex; flex-direction: column; gap: 4px; }
  .row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
  .busy { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 13px; }
</style>
