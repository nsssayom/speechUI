<script lang="ts">
  let { size = 22 }: { size?: number } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
  <rect width="64" height="64" rx="16" fill="#5b5bf0" />
  <g stroke="#fff" stroke-width="5.5" stroke-linecap="round"><path d="M16 28v8M24 21v22M32 15v34M40 23v18M48 29v6" /></g>
</svg>
