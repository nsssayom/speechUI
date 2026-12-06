<script lang="ts">
  import { app, ROUTES, type Route } from '../lib/app.svelte';
  import { session } from '../lib/session.svelte';
  import Icon, { type IconName } from './Icon.svelte';
  import Logo from './Logo.svelte';
  import UserMenu from './UserMenu.svelte';

  const ICON: Record<Route, IconName> = { speak: 'speak', voices: 'voices', transcribe: 'transcribe' };
  const eps = $derived(app.config?.endpoints ?? []);
</script>

<header>
  <a class="brand" href="#/speak" aria-label="speechUI"><Logo /><span><b>speech</b>UI</span></a>

  <nav class="tabs" aria-label="Pages">
    {#each ROUTES as r (r.id)}
      <a href="#/{r.id}" class:on={app.route === r.id} aria-current={app.route === r.id ? 'page' : undefined}>{r.label}</a>
    {/each}
  </nav>

  <div class="tools">
    <span class="state {app.status}" role="status" title={app.status === 'bad' ? app.statusText : app.endpoint}>
      <span class="dot" aria-hidden="true"></span>
      {#if app.status === 'bad'}<span>Can't reach {app.endpoint || 'the endpoint'}</span>
      {:else if app.status === 'busy'}<span>Connecting…</span>
      {:else if app.status === 'ok'}<span class="sr">Connected to {app.endpoint}</span>{/if}
    </span>
    {#if eps.length > 1}
      <select class="ep" aria-label="Endpoint" value={app.endpoint} onchange={(e) => app.setEndpoint(e.currentTarget.value)}>
        {#each eps as e (e.name)}<option value={e.name}>{e.name}</option>{/each}
      </select>
    {/if}
    <button class="icon-btn" aria-label="Switch theme" title="Theme" onclick={() => app.toggleTheme()}><Icon name={app.dark ? 'sun' : 'moon'} /></button>
    {#if session.phase === 'in'}<UserMenu />{/if}
  </div>
</header>

<nav class="bottom" aria-label="Pages">
  {#each ROUTES as r (r.id)}
    <a href="#/{r.id}" class:on={app.route === r.id} aria-current={app.route === r.id ? 'page' : undefined}><Icon name={ICON[r.id]} size={22} /><span>{r.label}</span></a>
  {/each}
</nav>

<style>
  header {
    position: sticky; top: 0; z-index: 30; display: flex; align-items: stretch; gap: 14px;
    height: 54px; padding: 0 20px; padding-top: env(safe-area-inset-top);
    background: var(--bg); border-bottom: 1px solid var(--line);
  }
  .brand { display: flex; align-items: center; gap: 9px; font-size: 15.5px; letter-spacing: -0.02em; white-space: nowrap; }
  .brand b { font-weight: 650; }
  .tabs { display: flex; gap: 22px; margin: 0 auto; }
  .tabs a { display: flex; align-items: center; font-size: 14px; color: var(--ink-3); border-bottom: 2px solid transparent; margin-bottom: -1px; padding-top: 2px; transition: color 0.15s, border-color 0.15s; }
  .tabs a:hover { color: var(--ink); }
  .tabs a.on { color: var(--ink); border-bottom-color: var(--ink); font-weight: 600; }
  .tools { display: flex; align-items: center; gap: 6px; }
  .state { display: flex; align-items: center; gap: 7px; font-size: 13px; color: var(--ink-2); margin-right: 4px; max-width: 260px; }
  .state span:not(.dot) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  /* each state has its own shape as well as its own colour: filled when connected, a ring while connecting, a bar when down */
  /* unslop-anything-ignore status-dot */
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--line-strong); flex: none; }
  .ok .dot { background: var(--good); }
  .busy .dot { background: transparent; border: 2px solid var(--ink-3); }
  .bad { color: var(--bad); }
  .bad .dot { width: 10px; height: 3px; border-radius: 2px; background: var(--bad); }
  .ep { background: var(--sunken); border-radius: var(--r-sm); padding: 5px 8px; font-size: 13px; max-width: 140px; width: auto; }
  .bottom { display: none; }
  @media (max-width: 640px) {
    header { padding: 0 12px; padding-top: env(safe-area-inset-top); height: calc(52px + env(safe-area-inset-top)); }
    .tabs { display: none; }
    .tools { margin-left: auto; }
    .state { max-width: 46vw; }
    .bottom {
      display: flex; position: fixed; z-index: 30; left: 0; right: 0; bottom: 0;
      padding: 6px 8px calc(6px + env(safe-area-inset-bottom));
      background: var(--bg); border-top: 1px solid var(--line);
    }
    .bottom a { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 4px 0; font-size: 11px; color: var(--ink-3); }
    .bottom a.on { color: var(--ink); font-weight: 600; }
  }
</style>
