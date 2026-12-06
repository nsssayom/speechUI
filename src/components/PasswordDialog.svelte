<script lang="ts">
  import { onMount } from 'svelte';
  import { MIN_PASSWORD, session } from '../lib/session.svelte';

  let { onclose }: { onclose: () => void } = $props();

  let old = $state('');
  let fresh = $state('');
  let again = $state('');
  let busy = $state(false);
  let error = $state('');
  let done = $state(false);
  let first = $state<HTMLInputElement>();

  onMount(() => first?.focus());

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy) return;
    if (fresh.length < MIN_PASSWORD) return void (error = `Use at least ${MIN_PASSWORD} characters.`);
    if (fresh !== again) return void (error = "The new passwords don't match.");
    busy = true;
    error = '';
    const r = await session.changePassword(old, fresh);
    busy = false;
    old = fresh = again = '';
    if (r.ok) done = true;
    else error = r.message;
  }
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onclose()} />

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="veil" onmousedown={(e) => e.target === e.currentTarget && onclose()}>
  <div class="dlg" role="dialog" aria-modal="true" aria-labelledby="pw-title">
    <h2 id="pw-title">Change password</h2>
    {#if done}
      <p class="ok" role="status">Password changed. Your other sessions were signed out.</p>
      <div class="actions"><button class="go" onclick={onclose}>Done</button></div>
    {:else}
      <form onsubmit={submit}>
        <input class="sr" name="username" autocomplete="username" value={session.user?.name ?? ''} readonly tabindex="-1" aria-hidden="true" />
        <label><span>Current password</span><input bind:this={first} bind:value={old} type="password" autocomplete="current-password" required /></label>
        <label><span>New password</span><input bind:value={fresh} type="password" autocomplete="new-password" minlength={MIN_PASSWORD} required /></label>
        <label><span>Repeat new password</span><input bind:value={again} type="password" autocomplete="new-password" required /></label>
        <p class="hint">At least {MIN_PASSWORD} characters.</p>
        <div class="msg" aria-live="polite">{#if error}<p class="err" role="alert">{error}</p>{/if}</div>
        <div class="actions">
          <button type="button" class="cancel" onclick={onclose}>Cancel</button>
          <button class="go" type="submit" disabled={busy || !old || !fresh || !again}>{busy ? 'Saving…' : 'Change password'}</button>
        </div>
      </form>
    {/if}
  </div>
</div>

<style>
  /* unslop-anything-ignore reduced-motion */
  .veil { position: fixed; inset: 0; z-index: 70; display: grid; place-items: center; padding: 16px; background: rgb(10 10 14 / 0.42); animation: fade 0.12s ease-out; }
  @keyframes fade { from { opacity: 0; } }
  .dlg { width: min(380px, 100%); background: var(--surface); border: 1px solid var(--line); border-radius: var(--r); box-shadow: var(--shadow-pop); padding: 22px 22px 18px; }
  h2 { margin: 0 0 14px; font-size: 16px; font-weight: 650; letter-spacing: -0.01em; }
  form { display: flex; flex-direction: column; gap: 12px; }
  label { display: flex; flex-direction: column; gap: 5px; }
  label span { font-size: 12.5px; color: var(--ink-2); }
  input:not(.sr) { background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--r-sm); padding: 9px 12px; font-size: 15px; transition: border-color 0.15s; }
  input:focus { border-color: var(--focus); box-shadow: 0 0 0 1px var(--focus); }
  input:focus-visible { outline: none; }
  .hint { margin: -4px 0 0; font-size: 12.5px; color: var(--ink-3); }
  .msg { min-height: 18px; }
  .err { margin: 0; color: var(--bad); font-size: 13.5px; }
  .ok { margin: 0 0 14px; color: var(--ink-2); font-size: 14px; }
  .actions { display: flex; justify-content: flex-end; gap: 8px; }
  .go { padding: 0 16px; height: 36px; border-radius: 10px; background: var(--accent); color: var(--accent-ink); font-weight: 600; font-size: 14px; }
  .go:disabled { opacity: 0.5; }
  .cancel { padding: 0 14px; height: 36px; border-radius: 10px; color: var(--ink-2); font-size: 14px; }
  .cancel:hover { background: var(--sunken); color: var(--ink); }
  @media (max-width: 420px) { input:not(.sr) { font-size: 16px; } }
</style>
