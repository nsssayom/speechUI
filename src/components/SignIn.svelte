<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/app.svelte';
  import { session } from '../lib/session.svelte';
  import Logo from './Logo.svelte';

  let name = $state(session.lastName);
  let password = $state('');
  let busy = $state(false);
  let error = $state('');
  let until = $state(0); // when a throttle ends (ms since epoch)
  let now = $state(Date.now());
  let nameEl = $state<HTMLInputElement>();
  let passEl = $state<HTMLInputElement>();

  const wait = $derived(Math.max(0, Math.ceil((until - now) / 1000)));
  const expired = $derived(session.phase === 'expired');

  $effect(() => {
    if (until <= Date.now()) return;
    now = Date.now();
    const t = setInterval(() => {
      now = Date.now();
      if (now >= until) {
        clearInterval(t);
        until = 0;
        error = '';
      }
    }, 250);
    return () => clearInterval(t);
  });

  onMount(() => {
    if (session.sso) {
      if (expired) app.stashDraft();       // keep what was typed across the round trip
      session.autoSignIn();
      return;
    }
    (name ? passEl : nameEl)?.focus();
  });

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (busy || wait || !name.trim() || !password) return;
    busy = true;
    error = '';
    const r = await session.login(name, password);
    busy = false;
    if (r.ok) return; // the app takes over
    password = '';
    if (r.kind === 'throttled') until = Date.now() + (r.retryAfter ?? 30) * 1000;
    else error = r.message;
    if (r.kind !== 'throttled') passEl?.focus();
  }

  function sso() {
    if (expired) app.stashDraft();
    session.ssoLogin();
  }
</script>

<div class="screen">
  <div class="card">
    <div class="brand">
      <Logo size={30} />
      <span><b>speech</b>UI</span>
    </div>

    {#if expired}
      <p class="note" role="status">Your session expired. Sign in again to carry on{session.sso ? '' : '; what you typed is kept'}.</p>
    {:else if session.sso}
      <p class="note">Sign in with your account to continue.</p>
    {/if}

    {#if session.sso}
      <button class="go" onclick={sso}>Sign in</button>
    {:else}
      <form onsubmit={submit}>
        <label>
          <span>Name</span>
          <input bind:this={nameEl} bind:value={name} name="username" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required />
        </label>
        <label>
          <span>Password</span>
          <input bind:this={passEl} bind:value={password} name="password" type="password" autocomplete="current-password" required />
        </label>
        <div class="msg" aria-live="polite">
          {#if wait}
            <p class="err">Too many attempts. Wait a moment before trying again.</p>
          {:else if error}
            <p class="err" role="alert">{error}</p>
          {/if}
        </div>
        <button class="go" type="submit" disabled={busy || wait > 0 || !name.trim() || !password}>
          {#if busy}<span class="spin" aria-hidden="true"></span>Signing in…{:else if wait}Try again in {wait} s{:else}Sign in{/if}
        </button>
      </form>
    {/if}
  </div>
</div>

<style>
  .screen { min-height: 100dvh; display: grid; place-items: center; padding: 24px 16px; }
  .card {
    width: min(360px, 100%); display: flex; flex-direction: column; gap: 18px;
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--r); box-shadow: var(--shadow); padding: 30px 28px 28px;
  }
  .brand { display: flex; align-items: center; justify-content: center; gap: 10px; font-size: 20px; letter-spacing: -0.02em; }
  .brand b { font-weight: 650; }
  .note { margin: 0; text-align: center; color: var(--ink-2); font-size: 14px; }
  form { display: flex; flex-direction: column; gap: 14px; }
  label { display: flex; flex-direction: column; gap: 5px; }
  label span { font-size: 12.5px; color: var(--ink-2); }
  input { background: var(--sunken); border: 1px solid transparent; border-radius: 10px; padding: 10px 12px; font-size: 15px; transition: border-color 0.15s; }
  input:focus { border-color: var(--accent); }
  input:focus-visible { outline: none; }
  .msg { min-height: 18px; margin: -6px 0; }
  .err { margin: 0; color: var(--bad); font-size: 13.5px; }
  .go {
    display: inline-flex; align-items: center; justify-content: center; gap: 8px; height: 42px; border-radius: 11px;
    background: var(--accent); color: var(--accent-ink); font-weight: 600; font-size: 15px; transition: opacity 0.15s;
  }
  .go:disabled { opacity: 0.5; }
  .go:not(:disabled):hover { opacity: 0.92; }
  .spin { width: 14px; height: 14px; border-radius: 50%; border: 2px solid currentColor; border-right-color: transparent; animation: turn 0.7s linear infinite; }
  @keyframes turn { to { transform: rotate(360deg); } }
  @media (max-width: 420px) { .card { padding: 26px 20px 22px; } input { font-size: 16px; } }
</style>
