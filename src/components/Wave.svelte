<script lang="ts" module>
  // One take plays at a time, as on a mixing desk: starting one pauses the one before.
  let playing: HTMLAudioElement | null = null;
</script>

<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { group, peaksFor } from '../lib/peaks';
  import { clock } from '../lib/transcript';
  import Icon from './Icon.svelte';

  let {
    src, blob, label, secs = null, autoplay = false, size = 'sm', bars = 72,
  }: {
    src: string;
    /** the audio itself, when the page already has it (a fresh take, a picked file): nothing is fetched to draw it */
    blob?: Blob;
    /** what is being played, for screen readers: "Take: The ferry to…" */
    label: string;
    /** the length, when known before the audio loads */
    secs?: number | null;
    autoplay?: boolean;
    size?: 'sm' | 'lg';
    bars?: number;
  } = $props();

  let el: HTMLAudioElement | undefined = $state();
  let root: HTMLDivElement | undefined = $state();
  let shape = $state<Float32Array | null>(null);
  let failed = $state(false);
  let time = $state(0);
  let length = $state(0);
  let paused = $state(true);
  let seen = $state(false);
  let width = $state(0);
  const FINE = 240;            // decoded once at this resolution, then grouped to what fits

  const dur = $derived(length || secs || 0);
  const done = $derived(dur ? Math.min(1, time / dur) : 0);
  // about 5 px a bar (3 px and a 2 px gap), never more than `bars`
  const count = $derived(width ? Math.max(12, Math.min(bars, Math.floor((width + 2) / 5))) : bars);
  const heights = $derived(shape ? group(shape, count) : Array.from({ length: count }, () => 0.12));

  onMount(() => {
    if (!root) return;
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { seen = true; io.disconnect(); } }, { rootMargin: '200px' });
    io.observe(root);
    return () => io.disconnect();
  });
  $effect(() => {
    if (!seen) return;
    const s = src;
    shape = null;
    failed = false;
    void peaksFor(s, FINE, blob).then((p) => {
      if (s !== src) return;
      if (p) { shape = p.bars; if (!length) length = p.secs; } else failed = true;
    });
  });
  onDestroy(() => { if (playing === el) playing = null; });

  function onplay() {
    if (playing && playing !== el) playing.pause();
    playing = el ?? null;
  }
  function toggle() {
    if (!el) return;
    if (el.paused) void el.play().catch(() => {});
    else el.pause();
  }
  /** Moves to `t` seconds; plays from there when asked (a click on a transcript line). */
  export function seek(t: number, play = false) {
    if (!el) return;
    el.currentTime = Math.max(0, dur ? Math.min(dur, t) : t);
    time = el.currentTime;
    if (play) void el.play().catch(() => {});
  }
  function at(e: PointerEvent) {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    if (dur) seek(((e.clientX - r.left) / r.width) * dur);
  }
  function down(e: PointerEvent) {
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    at(e);
  }
  function move(e: PointerEvent) {
    if ((e.currentTarget as HTMLElement).hasPointerCapture(e.pointerId)) at(e);
  }
  function key(e: KeyboardEvent) {
    const step = e.shiftKey ? 15 : 5;
    const go: Record<string, () => void> = {
      ArrowRight: () => seek(time + step), ArrowUp: () => seek(time + step),
      ArrowLeft: () => seek(time - step), ArrowDown: () => seek(time - step),
      Home: () => seek(0), End: () => seek(dur),
      ' ': toggle, Enter: toggle,
    };
    if (go[e.key]) { e.preventDefault(); go[e.key](); }
  }
</script>

<div class="wave {size}" bind:this={root}>
  <button class="play" class:on={!paused} onclick={toggle} aria-label="{paused ? 'Play' : 'Pause'}: {label}">
    <Icon name={paused ? 'play' : 'pause'} size={size === 'lg' ? 16 : 13} />
  </button>
  <div class="track" class:failed role="slider" tabindex="0" aria-label="Position in {label}"
       aria-valuemin={0} aria-valuemax={Math.round(dur)} aria-valuenow={Math.round(time)} aria-valuetext="{clock(time)} of {clock(dur)}"
       onpointerdown={down} onpointermove={move} onkeydown={key} bind:clientWidth={width}>
    {#each heights as h, i (i)}<span class:on={i / count < done} style:height="{h * 100}%"></span>{/each}
  </div>
  <span class="time num" aria-hidden="true">{time > 0 || !paused ? clock(time) : dur ? clock(dur) : '–:––'}</span>
  <audio bind:this={el} {src} {autoplay} preload={size === 'lg' ? 'auto' : 'none'} bind:currentTime={time} bind:duration={length} bind:paused {onplay} onended={() => seek(0)}></audio>
</div>

<style>
  .wave { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .play {
    width: 30px; height: 30px; border-radius: 50%; flex: none; display: grid; place-items: center;
    border: 1px solid var(--line-strong); color: var(--ink); transition: background-color 0.15s, border-color 0.15s, color 0.15s;
  }
  .play:hover { background: var(--sunken); }
  .play.on { background: var(--accent); border-color: transparent; color: var(--accent-ink); }
  .lg .play { width: 40px; height: 40px; background: var(--accent); border-color: transparent; color: var(--accent-ink); }
  .lg .play:hover { background: color-mix(in srgb, var(--accent) 88%, var(--ink)); }
  .track { flex: 1; min-width: 0; height: 28px; display: flex; align-items: center; gap: 2px; cursor: pointer; touch-action: none; border-radius: 4px; }
  .lg .track { height: 52px; gap: 2px; }
  .track span { flex: 1; min-width: 0; border-radius: 2px; background: var(--wave); transition: background-color 0.1s; }
  .track span.on { background: var(--wave-on); }
  .lg .track span:not(.on) { background: color-mix(in srgb, var(--wave-on) 38%, var(--wave)); }
  .track.failed span { opacity: 0.5; }
  .time { font-size: 12px; color: var(--ink-3); flex: none; min-width: 38px; text-align: right; }
  .lg .time { font-size: 13px; }
  audio { display: none; }
</style>
