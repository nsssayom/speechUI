<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from './lib/app.svelte';
  import { session, type Phase } from './lib/session.svelte';
  import Header from './components/Header.svelte';
  import SignIn from './components/SignIn.svelte';
  import Speak from './views/Speak.svelte';
  import Transcribe from './views/Transcribe.svelte';
  import Voices from './views/Voices.svelte';

  onMount(async () => {
    if ((await session.check()) !== 'out') void app.init();
  });

  // signing in after the page loaded fetches what the first, refused calls could not; signing out clears the screen
  let prev: Phase = 'loading';
  $effect(() => {
    const p = session.phase;
    if (p === 'in' && (prev === 'out' || prev === 'expired')) void app.init();
    if (p === 'out' && prev === 'in') app.reset();
    prev = p;
  });

  const TITLES = { speak: 'Speak', voices: 'Voices', transcribe: 'Transcribe' };
  $effect(() => { document.title = `${TITLES[app.route]} · speechUI`; });
</script>

{#if session.phase === 'loading'}
  <!-- asking the server who this is -->
{:else if session.gated}
  <SignIn />
{:else}
  <Header />
  <main>
    {#if app.route === 'voices'}<Voices />{:else if app.route === 'transcribe'}<Transcribe />{:else}<Speak />{/if}
  </main>
  {#if app.toastText}<div class="toast" role="status">{app.toastText}</div>{/if}
{/if}

<style>
  .toast {
    position: fixed; left: 50%; top: calc(68px + env(safe-area-inset-top)); transform: translateX(-50%); z-index: 60;
    background: var(--ink); color: var(--bg); padding: 8px 16px; border-radius: 99px; font-size: 13.5px; box-shadow: var(--shadow-pop);
    max-width: calc(100vw - 32px); text-align: center;
  }
</style>
