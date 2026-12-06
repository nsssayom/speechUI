import { describe, expect, it } from 'vitest';
import { group, outline } from './peaks';

const buf = (...channels: number[][]) => ({
  numberOfChannels: channels.length, length: channels[0].length, getChannelData: (c: number) => Float32Array.from(channels[c]),
});

describe('outline', () => {
  it('takes the loudest sample of each slice over every channel, scaled so the loudest bar is 1', () => {
    const o = outline(buf([0, 0.5, 0, 0], [0, 0, -0.25, 0]), 2);
    expect(o[0]).toBe(1);
    expect(o[1]).toBeCloseTo(0.5 ** 0.7, 6);
  });
  it('leaves silence at zero', () => {
    expect(Array.from(outline(buf([0, 0, 0, 0]), 4))).toEqual([0, 0, 0, 0]);
  });
});

describe('group', () => {
  it('groups fine bars into fewer, keeping each group\'s peak', () => {
    expect(group([0.1, 0.9, 0.3, 0.4], 2)).toEqual([0.9, 0.4]);
  });
  it('repeats bars when asked for more than there are, and ends', () => {
    expect(group([0.5, 1], 4)).toEqual([0.5, 0.5, 1, 1]);
  });
  it('keeps a floor for silence', () => {
    expect(group([0, 0], 2)).toEqual([0.08, 0.08]);
  });
  it('handles every count from 1 to 3x the input', () => {
    const fine = Array.from({ length: 240 }, (_, i) => (i % 7) / 7);
    for (let n = 1; n <= 720; n++) expect(group(fine, n)).toHaveLength(n);
  });
});
