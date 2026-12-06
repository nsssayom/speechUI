<script lang="ts">
  import { app, type Take } from '../lib/app.svelte';
  import { getJSON, sendJSON, say } from '../lib/api';
  import { FORMATS, PARAMS, voiceLabel, type ParamKey } from '../lib/speech';
  import { ago, bytes, secs } from '../lib/util';
  import Icon from './Icon.svelte';
  import Wave from './Wave.svelte';

  let q = $state('');
  let timer: ReturnType<typeof setTimeout> | null = null;

  function search() {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void app.loadTakes(q.trim()), 250);
  }
  const src = (t: Take) => t.url ?? `/api/takes/${t.id}/audio`;
  const dl = (t: Take) => t.url ?? `/api/takes/${t.id}/audio?download=1`;
  const ext = (t: Take) => FORMATS.find((f) => f.id === t.format)?.ext ?? 'mp3';
  const shown = (v: string) => (/^[A-Z]{2}_/.test(v) ? voiceLabel(v) : v);      // built-in names like US_Emma
  const fmt = (t: Take) => FORMATS.find((f) => f.id === t.format)?.label ?? t.format;

  async function reuse(t: Take) {
    try {
      const full = t.url ? null : await getJSON<Take & { text: string; params: Record<string, unknown> }>(`/api/takes/${t.id}`);
      const p = full?.params ?? {};
      const f = app.form;
      f.text = full?.text ?? t.text;
      if (typeof p.model === 'string' && app.tts.includes(p.model)) f.model = p.model;
      if (p.voice && typeof p.voice === 'object' && 'id' in p.voice && app.saved.some((v) => v.id === (p.voice as { id: string }).id)) {
        f.kind = 'saved';
        f.saved = (p.voice as { id: string }).id;
        f.style = typeof p.instructions === 'string' ? p.instructions : '';
      } else if (typeof p.voice === 'string') {
        f.kind = 'builtin';
        f.voice = p.voice;
        f.style = typeof p.instructions === 'string' ? p.instructions : '';
      } else if (typeof p.instructions === 'string' && !p.ref_text) {
        f.kind = 'describe';
        f.describe = p.instructions;
        f.style = '';
      }
      f.language = typeof p.language === 'string' ? p.language : '';
      if (typeof p.response_format === 'string') f.format = p.response_format;
      f.params = Object.fromEntries(PARAMS.filter((x) => typeof p[x.key] === 'number').map((x) => [x.key, p[x.key] as number])) as Partial<Record<ParamKey, number>>;
      scrollTo({ top: 0, behavior: 'smooth' });
      app.toast(p.ref_text ? 'Text and settings are back; add the clip again to clone.' : 'Text and settings are back in the form.');
    } catch (e) {
      app.toast(say(e));
    }
  }

  async function remove(t: Take) {
    if (t.url) {
      URL.revokeObjectURL(t.url);
      app.takes = app.takes.filter((x) => x !== t);
      return;
    }
    try {
      await sendJSON(`/api/takes/${t.id}`, 'DELETE');
      app.takes = app.takes.filter((x) => x.id !== t.id);
    } catch (e) {
      app.toast(say(e));
    }
  }

  let confirming = $state(false);
  async function clearAll() {
    if (!confirming) { confirming = true; setTimeout(() => (confirming = false), 4000); return; }
    confirming = false;
    try {
      await sendJSON('/api/takes', 'DELETE');
      app.takes = [];
    } catch (e) {
      app.toast(say(e));
    }
  }
</script>

<section class="takes" aria-label="Earlier takes">
  <div class="head">
    <h2>Takes</h2>
    {#if app.history}
      <label class="find"><Icon name="search" size={15} /><input placeholder="Search the text" bind:value={q} oninput={search} aria-label="Search takes" /></label>
      {#if app.takes.length}<button class="btn sm quiet danger" onclick={clearAll}>{confirming ? 'Delete them all?' : 'Clear'}</button>{/if}
    {/if}
  </div>
  {#if !app.takes.length}
    <p class="muted empty">{q ? 'Nothing matches.' : app.history ? 'What you make is kept here.' : 'Takes stay in this tab only: the server keeps no history.'}</p>
  {/if}
  <ul>
    {#each app.takes as t (t.url ?? t.id)}
      <li>
        <p class="text">{t.text}{t.chars > t.text.length ? '…' : ''}</p>
        <div class="line">
          <Wave src={src(t)} secs={t.secs} label="take, {shown(t.voice)}: {t.text.slice(0, 60)}" />
          <span class="acts">
          <button class="icon-btn" title="Use this text and these settings again" aria-label="Use again" onclick={() => reuse(t)}><Icon name="reuse" size={16} /></button>
          <a class="icon-btn" title="Download" aria-label="Download" href={dl(t)} download={`speech-${t.id}.${ext(t)}`}><Icon name="download" size={16} /></a>
          <button class="icon-btn danger" title="Delete" aria-label="Delete" onclick={() => remove(t)}><Icon name="trash" size={16} /></button>
          </span>
        </div>
        <p class="meta"><span class="who">{shown(t.voice)}</span> <span class="muted num">{[fmt(t), t.ms ? `made in ${secs(t.ms)}` : '', bytes(t.bytes), ago(t.t)].filter(Boolean).join(' · ')}</span></p>
      </li>
    {/each}
  </ul>
</section>

<style>
  .takes { display: flex; flex-direction: column; gap: 8px; }
  .head { display: flex; align-items: center; gap: 10px; padding: 0 2px 6px; }
  h2 { font-size: 15px; font-weight: 650; }
  .find { display: flex; align-items: center; gap: 6px; margin-left: auto; color: var(--ink-3); border: 1px solid var(--line-strong); border-radius: var(--r-sm); padding: 0 10px; height: 32px; width: min(220px, 50vw); }
  .find:focus-within { border-color: var(--focus); box-shadow: 0 0 0 1px var(--focus); }
  .find input { font-size: 13.5px; }
  .empty { margin: 4px 2px; font-size: 13.5px; }
  ul { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--line); }
  li { padding: 14px 2px 12px; border-bottom: 1px solid var(--line); display: flex; flex-direction: column; gap: 8px; }
  .text { margin: 0; font: 16px/1.5 var(--script); display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
  .line { display: flex; align-items: center; gap: 12px; }
  .line > :global(.wave) { flex: 1; }
  .acts { display: flex; gap: 2px; flex: none; }
  .meta { margin: 0; font-size: 12.5px; }
  .who { font-weight: 600; }
  @media (max-width: 640px) { .find input { font-size: 16px; } }
</style>
