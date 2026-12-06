/** Browser audio: decoding clips to mono WAV, recording from the microphone, and playing a WAV while it is still arriving. */
import { encodeWav, finishWav, parseWavHeader, pcm16ToFloat, type WavFormat } from './wav';

type Ctx = typeof AudioContext;
const AC = (): Ctx => (window.AudioContext ?? (window as unknown as { webkitAudioContext: Ctx }).webkitAudioContext);

/** Any audio or video file the browser can decode, as mono samples at `rate`. */
export async function decodeMono(blob: Blob, rate = 24000): Promise<Float32Array> {
  const ctx = new (AC())();
  try {
    const buf = await ctx.decodeAudioData(await blob.arrayBuffer());
    const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(buf.duration * rate)), rate);
    const src = off.createBufferSource();
    src.buffer = buf;
    src.connect(off.destination);                 // a one-channel destination mixes the channels down
    src.start();
    return (await off.startRendering()).getChannelData(0).slice();
  } finally {
    void ctx.close();
  }
}

/** The samples without quiet at either end (a little margin is left so words are not clipped). */
export function trimSilence(s: Float32Array, rate: number, threshold = 0.01, margin = 0.15): Float32Array {
  const win = Math.max(1, Math.round(rate * 0.02));
  const loud = (i: number) => {
    let peak = 0;
    for (let k = i; k < Math.min(s.length, i + win); k++) peak = Math.max(peak, Math.abs(s[k]));
    return peak > threshold;
  };
  let a = 0;
  while (a < s.length && !loud(a)) a += win;
  let b = s.length - win;
  while (b > a && !loud(b)) b -= win;
  if (a >= s.length) return s;
  const pad = Math.round(margin * rate);
  return s.subarray(Math.max(0, a - pad), Math.min(s.length, b + win + pad));
}

/** Where to end a clip that is too long: the quietest moment in its last `look` seconds before `maxSecs`, so a word is not cut. */
export function cutPoint(s: Float32Array, rate: number, maxSecs: number, look = 2.5): number {
  const end = Math.min(s.length, Math.floor(maxSecs * rate));
  const win = Math.round(rate * 0.04);
  let best = end, quiet = Infinity;
  for (let i = Math.max(0, end - Math.round(look * rate)); i + win <= end; i += Math.round(win / 2)) {
    let sum = 0;
    for (let k = i; k < i + win; k++) sum += s[k] * s[k];
    if (sum < quiet) { quiet = sum; best = i + Math.round(win / 2); }
  }
  return best;
}

/** A clip ready to clone from: mono 24 kHz WAV, quiet ends removed, at most `maxSecs` long (ended at a pause). */
export async function cloneSample(blob: Blob, maxSecs = 30): Promise<{ wav: Uint8Array; secs: number; cut: boolean }> {
  const rate = 24000;
  const s = trimSilence(await decodeMono(blob, rate), rate);
  const cut = s.length > maxSecs * rate;
  const kept = cut ? trimSilence(s.subarray(0, cutPoint(s, rate, maxSecs)), rate) : s;
  return { wav: encodeWav(kept, rate), secs: kept.length / rate, cut };
}

/** The best format this browser records in, and the file extension servers expect for it. */
export function recordingType(): { mime: string; ext: string } {
  const opts = [
    { mime: 'audio/webm;codecs=opus', ext: 'webm' }, { mime: 'audio/webm', ext: 'webm' },
    { mime: 'audio/mp4', ext: 'm4a' }, { mime: 'audio/ogg;codecs=opus', ext: 'ogg' },
  ];
  const ok = opts.find((o) => typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(o.mime));
  return ok ?? { mime: '', ext: 'webm' };
}

/** Microphone recording with a level meter. */
export class Recorder {
  level = $state(0);
  secs = $state(0);
  recording = $state(false);
  private rec: MediaRecorder | null = null;
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private chunks: Blob[] = [];
  private raf = 0;
  private t0 = 0;
  private done: ((b: Blob) => void) | null = null;
  readonly type = recordingType();

  async start(): Promise<void> {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('This browser cannot record here (it needs a secure https page).');
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
    this.rec = new MediaRecorder(this.stream, this.type.mime ? { mimeType: this.type.mime } : undefined);
    this.chunks = [];
    this.rec.ondataavailable = (e) => { if (e.data.size) this.chunks.push(e.data); };
    this.rec.onstop = () => this.done?.(new Blob(this.chunks, { type: this.rec?.mimeType || this.type.mime || 'audio/webm' }));
    this.rec.start(250);
    this.ctx = new (AC())();
    const an = this.ctx.createAnalyser();
    an.fftSize = 1024;
    this.ctx.createMediaStreamSource(this.stream).connect(an);
    const data = new Float32Array(an.fftSize);
    this.t0 = performance.now();
    this.recording = true;
    const loop = () => {
      an.getFloatTimeDomainData(data);
      let sum = 0;
      for (const x of data) sum += x * x;
      this.level = Math.min(1, Math.sqrt(sum / data.length) * 4);
      this.secs = (performance.now() - this.t0) / 1000;
      this.raf = requestAnimationFrame(loop);
    };
    loop();
  }

  /** Stops and gives the recording. */
  stop(): Promise<Blob> {
    return new Promise((ok) => {
      this.done = ok;
      cancelAnimationFrame(this.raf);
      this.recording = false;
      this.level = 0;
      if (this.rec && this.rec.state !== 'inactive') this.rec.stop();
      else ok(new Blob([]));
      this.stream?.getTracks().forEach((t) => t.stop());
      void this.ctx?.close();
      this.ctx = null;
    });
  }

  cancel(): void {
    this.done = null;
    void this.stop();
  }
}

/** Plays a WAV response while it downloads. Create it in the click handler: iOS only lets a page start audio from a tap. */
export class StreamPlayer {
  private ctx: AudioContext;
  private next = 0;
  private sources: AudioBufferSourceNode[] = [];
  private reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  private stopped = false;
  /** seconds received so far */
  received = $state(0);
  /** true while audio is coming out of the speakers */
  playing = $state(false);

  constructor() {
    this.ctx = new (AC())();
    void this.ctx.resume();
  }

  /** Reads the whole response, playing as it goes; resolves with the complete WAV (sizes fixed). */
  async play(res: Response): Promise<Uint8Array> {
    if (!res.body) throw new Error('This browser cannot read a response as it arrives.');
    this.reader = res.body.getReader();
    const all: Uint8Array[] = [];
    let total = 0;
    let head: Uint8Array = new Uint8Array(0);
    let fmt: WavFormat | null = null;
    let pending: Uint8Array = new Uint8Array(0);
    const minBytes = () => (fmt ? Math.round(fmt.rate * fmt.channels * 2 * 0.3) : 0);
    for (;;) {
      const { done, value } = await this.reader.read();
      if (this.stopped) break;
      if (value) { all.push(value); total += value.length; }
      if (!fmt) {
        head = concat([head, value ?? new Uint8Array(0)]);
        fmt = parseWavHeader(head);
        if (!fmt) {
          if (done) break;
          continue;
        }
        if (fmt.bits !== 16) throw new Error(`Cannot play ${fmt.bits}-bit audio as it arrives; turn off "Play while it is made".`);
        pending = head.subarray(fmt.dataOffset);
      } else if (value) pending = concat([pending, value]);
      if (pending.length >= minBytes() || (done && pending.length)) pending = this.schedule(pending, fmt);
      if (done) break;
    }
    const wav = concat(all, total);
    return parseWavHeader(wav) ? finishWav(wav) : wav;
  }

  private schedule(bytes: Uint8Array, fmt: WavFormat): Uint8Array {
    const frame = fmt.channels * 2;
    const usable = bytes.length - (bytes.length % frame);
    if (!usable) return bytes;
    const chans = pcm16ToFloat(bytes.subarray(0, usable), fmt.channels);
    const buf = this.ctx.createBuffer(fmt.channels, chans[0].length, fmt.rate);
    chans.forEach((c, i) => buf.copyToChannel(c as Float32Array<ArrayBuffer>, i));
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.ctx.destination);
    const at = Math.max(this.next, this.ctx.currentTime + 0.08);
    src.start(at);
    this.next = at + buf.duration;
    this.received += buf.duration;
    this.playing = true;
    src.onended = () => {
      this.sources = this.sources.filter((s) => s !== src);
      if (!this.sources.length) this.playing = false;
    };
    this.sources.push(src);
    return bytes.slice(usable);
  }

  stop(): void {
    this.stopped = true;
    void this.reader?.cancel().catch(() => {});
    for (const s of this.sources) try { s.stop(); } catch { /* already ended */ }
    this.sources = [];
    this.playing = false;
    void this.ctx.close();
  }

  /** Lets the last scheduled audio finish, then frees the audio context. */
  finish(): void {
    const wait = Math.max(0, this.next - this.ctx.currentTime) * 1000 + 200;
    setTimeout(() => { if (!this.stopped) void this.ctx.close(); this.playing = false; }, wait);
  }
}

function concat(parts: Uint8Array[], total = parts.reduce((n, p) => n + p.length, 0)): Uint8Array {
  const out = new Uint8Array(total);
  let i = 0;
  for (const p of parts) { out.set(p, i); i += p.length; }
  return out;
}

/** Reads a file as base64 (no data: prefix). */
export function fileBase64(blob: Blob): Promise<string> {
  return new Promise((ok, bad) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).replace(/^data:[^,]*,/, ''));
    r.onerror = () => bad(r.error);
    r.readAsDataURL(blob);
  });
}
