<script lang="ts">
  import { app } from '../lib/app.svelte';
  import { copyText } from '../lib/util';
  import Icon from './Icon.svelte';

  let { code, note = '' }: { code: string; note?: string } = $props();
</script>

<div class="code">
  <div class="head">
    <span class="label">The same request with curl</span>
    <button class="btn sm quiet" onclick={async () => app.toast((await copyText(code)) ? 'Copied' : 'Copy failed: select the text instead')}><Icon name="copy" size={14} />Copy</button>
  </div>
  <pre>{code}</pre>
  {#if note}<p class="muted">{note}</p>{/if}
</div>

<style>
  .code { display: flex; flex-direction: column; gap: 6px; }
  .head { display: flex; align-items: center; justify-content: space-between; }
  pre {
    margin: 0; padding: 12px; border-radius: var(--r-sm); background: var(--sunken); font: 12px/1.5 var(--mono);
    overflow: auto; max-height: 320px; white-space: pre; user-select: all;
  }
  p { margin: 0; font-size: 12.5px; }
</style>
