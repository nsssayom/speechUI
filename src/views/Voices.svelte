<script lang="ts">
  import { onDestroy } from 'svelte';
  import { app } from '../lib/app.svelte';
  import { check, say, sendJSON } from '../lib/api';
  import { apiFetch } from '../lib/http';
  import { cloneSample } from '../lib/audio.svelte';
  import { LANGUAGES, languagesFor, refSecsFor, tooLong, type Clip, type SavedVoice } from '../lib/speech';
  import { toBase64 } from '../lib/wav';
  import { ago } from '../lib/util';
  import ClipInput from '../components/ClipInput.svelte';
  import Icon from '../components/Icon.svelte';
  import Wave from '../components/Wave.svelte';

  const TRY_LINE = 'Hello! This is how I sound when I read your words aloud.';

  let creating = $state(false);
  let kind = $state<'clone' | 'design'>('clone');
  let draft = $state({ name: '', prompt: '', language: '', consent: false, transcript: '', clip: null as Clip | null });
  let error = $state('');
  let saving = $state(false);
  let editing = $state<string | null>(null);
  let edit = $state({ name: '', prompt: '', transcript: '' });
  let trying = $state<string | null>(null);
  let tryUrl = $state<{ id: string; url: string } | null>(null);
  let confirmDel = $state<string | null>(null);

  const model = $derived(app.tts.includes(app.form.model) ? app.form.model : app.tts[0] ?? '');
  const maxRef = $derived(refSecsFor(model, app.limits.max_secs));
  let shortening = $state<string | null>(null);

  /** A clone longer than the model clones from well, cut at a pause to fit and its words written again for the shorter clip. */
  async function shorten(v: SavedVoice) {
    shortening = v.id;
    try {
      const blob = await (await check(await apiFetch(`/api/voices/${v.id}/sample`))).blob();
      const s = await cloneSample(blob, maxRef);
      const words = await app.transcribeWav(s.wav);
      if (!words) throw new Error('There is no transcription model to write what the shorter clip says; record a shorter clip instead.');
      await sendJSON(`/api/voices/${v.id}`, 'PATCH', { sample: toBase64(s.wav), transcript: words });
      await app.loadSaved();
      app.toast(`“${v.name}” now clones from ${Math.round(s.secs)} s. Its words were written again: check them with Edit.`);
    } catch (e) {
      app.toast(say(e));
    } finally {
      shortening = null;
    }
  }
  const ready = $derived(!!draft.name.trim() && (kind === 'design' ? !!draft.prompt.trim() : !!draft.clip && !!draft.transcript.trim() && draft.consent));
  const full = $derived(app.saved.length >= app.limits.max_voices);
  onDestroy(() => { if (tryUrl) URL.revokeObjectURL(tryUrl.url); });

  function start(k: 'clone' | 'design') {
    kind = k;
    draft = { name: '', prompt: '', language: '', consent: false, transcript: '', clip: null };
    error = '';
    creating = true;
  }

  async function save() {
    error = '';
    saving = true;
    try {
      const body = kind === 'clone'
        ? { type: 'clone', name: draft.name, sample: draft.clip?.b64, transcript: draft.transcript, prompt: draft.prompt, language: draft.language, consent: draft.consent }
        : { type: 'design', name: draft.name, prompt: draft.prompt, language: draft.language };
      const v = await sendJSON<SavedVoice>('/api/voices', 'POST', body);
      await app.loadSaved();
      creating = false;
      app.toast(`Saved “${v.name}”.`);
    } catch (e) {
      error = say(e);
    } finally {
      saving = false;
    }
  }

  /** Speaks a short line in a voice, without keeping it in the history. */
  async function hear(key: string, voiceFields: Record<string, unknown>) {
    if (!model) { app.toast('This endpoint has no speech model.'); return; }
    trying = key;
    try {
      const res = await check(await apiFetch(app.proxy('v1/audio/speech'), {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Keep': '0' },
        body: JSON.stringify({ model, input: TRY_LINE, response_format: 'mp3', ...voiceFields }),
      }));
      if (tryUrl) URL.revokeObjectURL(tryUrl.url);
      tryUrl = { id: key, url: URL.createObjectURL(await res.blob()) };
    } catch (e) {
      app.toast(say(e));
    } finally {
      trying = null;
    }
  }
  const draftFields = () => kind === 'clone'
    ? { ref_audio: draft.clip?.b64, ref_text: draft.transcript, ...(draft.prompt ? { instructions: draft.prompt } : {}), ...(draft.language ? { language: draft.language } : {}) }
    : { instructions: draft.prompt, ...(draft.language ? { language: draft.language } : {}) };

  function startEdit(v: SavedVoice) {
    editing = v.id;
    edit = { name: v.name, prompt: v.prompt, transcript: v.transcript };
  }
  async function saveEdit(v: SavedVoice) {
    try {
      await sendJSON(`/api/voices/${v.id}`, 'PATCH', v.type === 'clone' ? edit : { name: edit.name, prompt: edit.prompt });
      editing = null;
      await app.loadSaved();
    } catch (e) {
      app.toast(say(e));
    }
  }
  async function remove(v: SavedVoice) {
    if (confirmDel !== v.id) { confirmDel = v.id; setTimeout(() => { if (confirmDel === v.id) confirmDel = null; }, 4000); return; }
    confirmDel = null;
    try {
      await sendJSON(`/api/voices/${v.id}`, 'DELETE');
      await app.loadSaved();
    } catch (e) {
      app.toast(say(e));
    }
  }
</script>

<div class="voices">
  <div class="head">
    <h1>Voices</h1>
    {#if app.history}<span class="muted num">{app.saved.length} of {app.limits.max_voices}</span>{/if}
    <span class="grow"></span>
    {#if app.history && !creating}
      <button class="btn" onclick={() => start('design')} disabled={full}><Icon name="pencil" size={15} />Design</button>
      <button class="btn primary" onclick={() => start('clone')} disabled={full}><Icon name="mic" size={15} />Clone a voice</button>
    {/if}
  </div>

  {#if !app.history}
    <p class="muted">Saved voices need the server's database (start it with <code>--db</code>).</p>
  {/if}

  {#if creating}
    <section class="sheet editor" aria-label="New voice">
      <div class="seg" role="radiogroup" aria-label="Kind of voice">
        <button role="radio" aria-checked={kind === 'clone'} class:on={kind === 'clone'} onclick={() => (kind = 'clone')}>Clone from a clip</button>
        <button role="radio" aria-checked={kind === 'design'} class:on={kind === 'design'} onclick={() => (kind = 'design')}>Design from words</button>
      </div>

      <label class="field"><span class="label">Name</span>
        <input class="input" bind:value={draft.name} maxlength="60" placeholder={kind === 'clone' ? 'Whose voice this is' : 'Narrator, Robot, Grandma…'} />
      </label>

      {#if kind === 'clone'}
        <ClipInput bind:clip={draft.clip} bind:transcript={draft.transcript} maxSecs={maxRef} />
        <label class="field"><span class="label">Style <em>optional, used every time</em></span>
          <input class="input" bind:value={draft.prompt} placeholder="Calm and clear" />
        </label>
      {:else}
        <label class="field"><span class="label">Describe the voice</span>
          <textarea class="input" rows="3" bind:value={draft.prompt} placeholder="An elderly man with a deep, gravelly voice, speaking slowly and kindly"></textarea>
        </label>
      {/if}

      <label class="field lang"><span class="label">Language <em>optional</em></span>
        <select class="input" bind:value={draft.language}>
          {#each languagesFor(app.form.model) as [id, label] (id)}<option value={id}>{label}</option>{/each}
        </select>
      </label>

      {#if kind === 'clone'}
        <label class="check"><input type="checkbox" bind:checked={draft.consent} /><span>The person in this clip agreed to having their voice cloned and used here.</span></label>
      {/if}

      {#if tryUrl?.id === 'draft'}<Wave src={tryUrl.url} autoplay label="the new voice saying a test line" />{/if}
      {#if error}<p class="err" role="alert">{error}</p>{/if}

      <div class="actions">
        <button class="btn quiet" onclick={() => (creating = false)}>Cancel</button>
        <span class="grow"></span>
        <button class="btn" onclick={() => hear('draft', draftFields())}
                disabled={trying !== null || (kind === 'clone' ? !draft.clip || !draft.transcript.trim() : !draft.prompt.trim())}>
          {#if trying === 'draft'}<span class="spin"></span>{:else}<Icon name="play" size={13} />{/if}Try it
        </button>
        <button class="btn primary" onclick={save} disabled={!ready || saving}>{saving ? 'Saving…' : 'Save voice'}</button>
      </div>
    </section>
  {/if}

  {#if app.history && !app.saved.length && !creating}
    <div class="empty">
      <Icon name="voices" size={24} />
      <p>Clone a voice from a few seconds of someone speaking, or design one by describing it. Saved voices appear in Speak, under <b>Saved</b>.</p>
    </div>
  {/if}

  <ul class="grid">
    {#each app.saved as v (v.id)}
      <li class="voice">
        {#if editing === v.id}
          <input class="input" bind:value={edit.name} maxlength="60" aria-label="Name" />
          {#if v.type === 'clone'}
            <label class="field"><span class="label">What the clip says</span><textarea class="input" rows="3" bind:value={edit.transcript}></textarea></label>
            <label class="field"><span class="label">Style <em>optional</em></span><input class="input" bind:value={edit.prompt} /></label>
          {:else}
            <label class="field"><span class="label">Description</span><textarea class="input" rows="3" bind:value={edit.prompt}></textarea></label>
          {/if}
          <div class="actions">
            <button class="btn sm quiet" onclick={() => (editing = null)}>Cancel</button>
            <span class="grow"></span>
            <button class="btn sm primary" onclick={() => saveEdit(v)}>Save</button>
          </div>
        {:else}
          <div class="top">
            <h3>{v.name}</h3>
            <span class="kind muted num">{v.type === 'clone' ? `cloned from ${v.secs.toFixed(0)} s` : 'designed'}</span>
          </div>
          <p class="desc">{v.type === 'clone' ? `“${v.transcript}”` : v.prompt}</p>
          {#if v.type === 'clone' && v.prompt}<p class="muted small">Style: {v.prompt}</p>{/if}
          <p class="muted small">{[v.language ? LANGUAGES.find(([id]) => id === v.language)?.[1] ?? v.language : '', `saved ${ago(v.created_at * 1000)}`].filter(Boolean).join(' · ')}</p>
          {#if v.type === 'clone'}<Wave src="/api/voices/{v.id}/sample" secs={v.secs} label="the clip {v.name} is cloned from" />{/if}
          {#if v.type === 'clone' && tooLong(v.secs, model, app.limits.max_secs)}
            <div class="long">
              <span class="small">{Math.round(v.secs)} s is more than {model} clones from well ({maxRef} s): it can loop or skip words.</span>
              <button class="btn sm" onclick={() => shorten(v)} disabled={shortening !== null}>
                {#if shortening === v.id}<span class="spin"></span>Shortening…{:else}Shorten to {maxRef} s{/if}
              </button>
            </div>
          {/if}
          {#if tryUrl?.id === v.id}<Wave src={tryUrl.url} autoplay label="{v.name} saying a test line" />{/if}
          <div class="actions">
            <button class="btn sm" onclick={() => app.useVoice(v)}><Icon name="speak" size={14} />Use</button>
            <button class="btn sm" onclick={() => hear(v.id, { voice: { id: v.id } })} disabled={trying !== null}>
              {#if trying === v.id}<span class="spin"></span>{:else}<Icon name="play" size={12} />{/if}Try
            </button>
            <button class="icon-btn" title="Edit" aria-label="Edit {v.name}" onclick={() => startEdit(v)}><Icon name="pencil" size={16} /></button>
            <button class="btn sm quiet danger" title="Delete" aria-label="Delete {v.name}" onclick={() => remove(v)}>
              {#if confirmDel === v.id}Delete?{:else}<Icon name="trash" size={16} />{/if}
            </button>
          </div>
        {/if}
      </li>
    {/each}
  </ul>
</div>

<style>
  .long { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 8px 12px; border-left: 3px solid var(--warn); background: color-mix(in srgb, var(--warn) 9%, transparent); color: var(--ink); }
  .voices { max-width: 860px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }
  .head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
  .head .btn { align-self: center; }
  h1 { font-size: 22px; font-weight: 650; }
  .editor { padding: 18px; display: flex; flex-direction: column; gap: 16px; }
  .lang { max-width: 240px; }
  .actions { display: flex; align-items: center; gap: 8px; }
  .empty { display: flex; align-items: flex-start; gap: 14px; padding: 8px 2px; color: var(--ink-2); max-width: 560px; }
  .empty p { margin: 0; font-size: 14.5px; line-height: 1.55; }
  .grid { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--line); }
  .voice { padding: 16px 2px; border-bottom: 1px solid var(--line); display: flex; flex-direction: column; gap: 8px; }
  .top { display: flex; align-items: baseline; gap: 10px; }
  h3 { font-size: 16px; font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .kind { font-size: 12.5px; flex: none; }
  .desc { margin: 0; font: 15px/1.5 var(--script); color: var(--ink-2); display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .small { margin: 0; font-size: 12.5px; }
  code { font-size: 12.5px; background: var(--sunken); padding: 1px 5px; border-radius: 5px; }
  @media (max-width: 640px) {
    .voices { padding: 12px 12px calc(84px + env(safe-area-inset-bottom)); }
    .head .btn { flex: 1; }
    .head h1 { flex-basis: 50%; }
  }
</style>
