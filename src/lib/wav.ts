/** 16-bit PCM WAV: written for clips sent to the server (clone samples, recordings), read for audio streamed back. */

export interface WavFormat {
  rate: number;
  channels: number;
  bits: number;
  /** byte offset of the samples */
  dataOffset: number;
  /** bytes of samples the header claims (streamed WAVs say 0xFFFFFFFF: unknown) */
  dataBytes: number;
}

const ascii = (b: Uint8Array, at: number) => String.fromCharCode(b[at], b[at + 1], b[at + 2], b[at + 3]);

/** The format of a WAV from its first bytes, or null until enough has arrived (or when it is not a WAV). */
export function parseWavHeader(b: Uint8Array): WavFormat | null {
  if (b.length < 12 || ascii(b, 0) !== 'RIFF' || ascii(b, 8) !== 'WAVE') return null;
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let i = 12;
  let fmt: Omit<WavFormat, 'dataOffset' | 'dataBytes'> | null = null;
  while (i + 8 <= b.length) {
    const id = ascii(b, i);
    const size = v.getUint32(i + 4, true);
    if (id === 'fmt ') {
      if (i + 24 > b.length) return null;
      fmt = { channels: v.getUint16(i + 10, true), rate: v.getUint32(i + 12, true), bits: v.getUint16(i + 22, true) };
    } else if (id === 'data') {
      return fmt ? { ...fmt, dataOffset: i + 8, dataBytes: size } : null;
    }
    i += 8 + size + (size & 1);
  }
  return null;
}

/** Mono float samples (−1…1) as a 16-bit WAV file. */
export function encodeWav(samples: Float32Array, rate: number): Uint8Array {
  const out = new Uint8Array(44 + samples.length * 2);
  const v = new DataView(out.buffer);
  const put = (at: number, s: string) => { for (let k = 0; k < 4; k++) out[at + k] = s.charCodeAt(k); };
  put(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); put(8, 'WAVE');
  put(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  put(36, 'data'); v.setUint32(40, samples.length * 2, true);
  for (let k = 0; k < samples.length; k++) {
    const x = Math.max(-1, Math.min(1, samples[k]));
    v.setInt16(44 + k * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
  }
  return out;
}

/** 16-bit little-endian PCM bytes (any whole number of frames) as float samples, one array per channel. */
export function pcm16ToFloat(bytes: Uint8Array, channels = 1): Float32Array[] {
  const frames = Math.floor(bytes.length / (2 * channels));
  const v = new DataView(bytes.buffer, bytes.byteOffset, frames * 2 * channels);
  const out = Array.from({ length: channels }, () => new Float32Array(frames));
  for (let f = 0; f < frames; f++) for (let c = 0; c < channels; c++) out[c][f] = v.getInt16((f * channels + c) * 2, true) / 0x8000;
  return out;
}

/** A finished WAV whose header still says "unknown length" (as streamed), with the real sizes written in. */
export function finishWav(b: Uint8Array): Uint8Array {
  const f = parseWavHeader(b);
  if (!f) return b;
  const out = b.slice();
  const v = new DataView(out.buffer);
  v.setUint32(4, out.length - 8, true);
  v.setUint32(f.dataOffset - 4, out.length - f.dataOffset, true);
  return out;
}

/** Seconds of audio in a WAV, from its header and length. */
export function wavSeconds(b: Uint8Array): number {
  const f = parseWavHeader(b);
  if (!f || !f.rate || !f.channels || !f.bits) return 0;
  return (b.length - f.dataOffset) / (f.rate * f.channels * (f.bits / 8));
}

/** Base64 of bytes, in pieces (String.fromCharCode on a large array overflows the stack). */
export function toBase64(b: Uint8Array): string {
  let s = '';
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return btoa(s);
}
