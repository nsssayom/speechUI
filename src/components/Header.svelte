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
    <span class="dot {app.status}" title={app.status === 'bad' ? app.statusText : app.endpoint}></span>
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
    position: sticky; top: 0; z-index: 30; display: flex; align-items: center; gap: 14px;
    height: 56px; padding: 0 18px; padding-top: env(safe-area-inset-top);
    background: color-mix(in srgb, var(--bg) 82%, transparent); backdrop-filter: blur(14px) saturate(1.4); -webkit-backdrop-filter: blur(14px) saturate(1.4);
    border-bottom: 1px solid color-mix(in srgb, var(--line) 70%, transparent);
  }
  .brand { display: flex; align-items: center; gap: 9px; font-size: 15.5px; letter-spacing: -0.02em; white-space: nowrap; }
  .brand b { font-weight: 650; }
  .tabs { display: flex; gap: 2px; margin: 0 auto; background: var(--sunken); padding: 3px; border-radius: 11px; }
  .tabs a { padding: 5px 14px; border-radius: 8px; font-size: 13.5px; color: var(--ink-2); transition: color 0.15s; }
  .tabs a:hover { color: var(--ink); }
  .tabs a.on { background: var(--surface); color: var(--ink); font-weight: 550; box-shadow: 0 1px 2px rgb(0 0 0 / 0.08); }
  .tools { display: flex; align-items: center; gap: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--line-strong); margin-right: 4px; }
  .dot.ok { background: var(--good); }
  .dot.bad { background: var(--bad); }
  .dot.busy { background: var(--warn); animation: pulse 1s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: 0.3; } }
  .ep { background: var(--sunken); border-radius: 9px; padding: 5px 8px; font-size: 13px; max-width: 140px; width: auto; }
  .bottom { display: none; }
  @media (max-width: 640px) {
    header { padding: 0 12px; padding-top: env(safe-area-inset-top); height: calc(52px + env(safe-area-inset-top)); }
    .tabs { display: none; }
    .tools { margin-left: auto; }
    .bottom {
      display: flex; position: fixed; z-index: 30; left: 0; right: 0; bottom: 0;
      padding: 6px 8px calc(6px + env(safe-area-inset-bottom));
      background: color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter: blur(14px) saturate(1.4); -webkit-backdrop-filter: blur(14px) saturate(1.4);
      border-top: 1px solid color-mix(in srgb, var(--line) 70%, transparent);
    }
    .bottom a { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 4px 0; font-size: 11px; color: var(--ink-3); }
    .bottom a.on { color: var(--accent); }
  }
</style>
