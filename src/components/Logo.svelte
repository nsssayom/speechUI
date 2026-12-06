<script lang="ts">
  let { size = 22 }: { size?: number } = $props();
</script>

<!-- the mark is a waveform, the thing the app makes: amber like a studio's on-air light -->
<svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
  <rect width="64" height="64" rx="14" fill="#f0a03c" />
  <g stroke="#1d1b18" stroke-width="5.5" stroke-linecap="round"><path d="M14 29v6M22 22v20M30 14v36M38 24v16M46 19v26M54 29v6" /></g>
</svg>
