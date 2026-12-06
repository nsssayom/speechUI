/** Waveform outlines: the loudness of an audio file in a fixed number of bars, for drawing it. */

export interface Peaks { bars: Float32Array; secs: number }

const RATE = 3000;            // the lowest rate a decoder must offer: enough for an outline, and an hour of audio is ~40 MB, not ~700
const cache = new Map<string, Promise<Peaks | null>>();

/** Bars of 0..1 for `src` (a URL), decoded once per source and kept; null when the browser cannot decode it (raw PCM, say). */
export function peaksFor(src: string, count: number, blob?: Blob): Promise<Peaks | null> {
  const key = `${count}:${src}`;
  let p = cache.get(key);
  if (!p) {
    p = load(src, count, blob).catch(() => null);
    cache.set(key, p);
    if (cache.size > 200) cache.delete(cache.keys().next().value as string);
  }
  return p;
}

async function load(src: string, count: number, blob?: Blob): Promise<Peaks | null> {
  const data = blob ? await blob.arrayBuffer() : await (await fetch(src, { credentials: 'same-origin' })).arrayBuffer();
  const ctx = new OfflineAudioContext(1, 1, RATE);      // decodes and resamples to RATE without needing a user gesture
  const buf = await ctx.decodeAudioData(data);
  return { bars: outline(buf, count), secs: buf.duration };
}

/** The peak of each of `count` equal slices, mixed over channels and scaled so the loudest bar is 1. */
export function outline(buf: { numberOfChannels: number; length: number; getChannelData(c: number): Float32Array }, count: number): Float32Array {
  const out = new Float32Array(count);
  const per = buf.length / count;
  for (let c = 0; c < buf.numberOfChannels; c++) {
    const d = buf.getChannelData(c);
    for (let i = 0; i < count; i++) {
      let peak = 0;
      for (let k = Math.floor(i * per), end = Math.min(d.length, Math.floor((i + 1) * per)); k < end; k++) {
        const v = Math.abs(d[k]);
        if (v > peak) peak = v;
      }
      if (peak > out[i]) out[i] = peak;
    }
  }
  let max = 0;
  for (const v of out) if (v > max) max = v;
  if (max > 0) for (let i = 0; i < count; i++) out[i] = (out[i] / max) ** 0.7;    // a gentle curve: quiet passages stay visible, loud ones still stand out
  return out;
}

/** `fine` bars grouped into `count` (the loudest of each group), with a floor so silence still shows as a line. */
export function group(fine: ArrayLike<number>, count: number, floor = 0.08): number[] {
  const out: number[] = [];
  for (let i = 0; i < count; i++) {
    const from = Math.floor((i * fine.length) / count);
    const to = Math.max(from + 1, Math.floor(((i + 1) * fine.length) / count));
    let m = 0;
    for (let k = from; k < to && k < fine.length; k++) m = Math.max(m, fine[k]);
    out.push(Math.max(floor, m));
  }
  return out;
}
