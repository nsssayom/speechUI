import { describe, expect, it } from 'vitest';
import { encodeWav, finishWav, parseWavHeader, pcm16ToFloat, toBase64, wavSeconds } from './wav';

describe('wav', () => {
  it('writes a WAV it can read back', () => {
    const s = new Float32Array([0, 0.5, -0.5, 1, -1, 2]);
    const b = encodeWav(s, 16000);
    const f = parseWavHeader(b)!;
    expect(f).toMatchObject({ rate: 16000, channels: 1, bits: 16, dataOffset: 44, dataBytes: 12 });
    const back = pcm16ToFloat(b.subarray(44))[0];
    expect(back[1]).toBeCloseTo(0.5, 3);
    expect(back[2]).toBeCloseTo(-0.5, 3);
    expect(back[5]).toBeCloseTo(1, 3);          // clipped
    expect(wavSeconds(encodeWav(new Float32Array(24000), 16000))).toBeCloseTo(1.5);
  });
  it('waits for the header, and refuses what is not a WAV', () => {
    const b = encodeWav(new Float32Array(10), 8000);
    expect(parseWavHeader(b.subarray(0, 30))).toBeNull();
    expect(parseWavHeader(new TextEncoder().encode('ID3 not a wav at all, really'))).toBeNull();
  });
  it('fixes a streamed header', () => {
    const b = encodeWav(new Float32Array(100), 8000);
    const v = new DataView(b.buffer);
    v.setUint32(4, 0xffffffff, true); v.setUint32(40, 0xffffffff, true);
    expect(parseWavHeader(b)!.dataBytes).toBe(0xffffffff);
    const fixed = finishWav(b);
    expect(parseWavHeader(fixed)!.dataBytes).toBe(200);
    expect(new DataView(fixed.buffer).getUint32(4, true)).toBe(fixed.length - 8);
  });
  it('reads interleaved stereo and ignores a half frame', () => {
    const b = new Uint8Array(new Int16Array([16384, -16384, 0, 8192, 7]).buffer);
    const [l, r] = pcm16ToFloat(b, 2);
    expect(l.length).toBe(2);
    expect(l[0]).toBeCloseTo(0.5); expect(r[0]).toBeCloseTo(-0.5); expect(r[1]).toBeCloseTo(0.25);
  });
  it('base64s large arrays', () => {
    const b = new Uint8Array(100000).fill(65);
    expect(atob(toBase64(b)).length).toBe(100000);
  });
});
