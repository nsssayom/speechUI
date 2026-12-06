<script lang="ts">
  import { clickOutside, portal } from '../lib/actions';
  import { session } from '../lib/session.svelte';
  import PasswordDialog from './PasswordDialog.svelte';

  let open = $state(false);
  let changing = $state(false);

  const name = $derived(session.user?.name ?? '');
  const role = $derived(session.user?.role ?? '');
</script>

<div class="menu" use:clickOutside={() => (open = false)}>
  <button class="avatar" class:on={open} aria-label="Account: {name}" title={name} aria-haspopup="true" aria-expanded={open} onclick={() => (open = !open)}>{name.slice(0, 1).toUpperCase() || '?'}</button>
  {#if open}
    <div class="pop" role="menu" aria-label="Account">
      <div class="who"><span class="n">{name}</span>{#if role}<span class="r">{role}</span>{/if}</div>
      <div class="sep"></div>
      {#if !session.sso}
        <button class="row" role="menuitem" onclick={() => { open = false; changing = true; }}>Change password</button>
      {/if}
      <button class="row" role="menuitem" onclick={() => { open = false; void session.logout(); }}>Sign out</button>
    </div>
  {/if}
</div>

{#if changing}<div use:portal><PasswordDialog onclose={() => (changing = false)} /></div>{/if}

<style>
  .menu { position: relative; margin-left: 4px; }
  .avatar { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; font-size: 13px; font-weight: 650; background: var(--sunken); color: var(--ink); border: 1px solid var(--line-strong); transition: border-color 0.15s; }
  .avatar:hover, .avatar.on { border-color: var(--ink-3); }
  .pop {
    position: absolute; right: 0; top: 40px; width: 220px; z-index: 40; padding: 6px;
    /* unslop-anything-ignore reduced-motion */
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--r); box-shadow: var(--shadow-pop); animation: in 0.12s ease-out;
  }
  @keyframes in { from { opacity: 0; transform: translateY(-4px); } }
  .who { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; padding: 8px 10px; }
  .n { font-weight: 600; font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .r { color: var(--ink-3); font-size: 12px; flex: none; }
  .sep { border-top: 1px solid var(--line); margin: 4px 0; }
  .row { display: flex; width: 100%; padding: 8px 10px; border-radius: 9px; text-align: left; font-size: 14px; }
  .row:hover { background: var(--sunken); }
</style>
