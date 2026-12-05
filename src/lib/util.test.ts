import { describe, expect, it } from 'vitest';
import { ago, bytes, secs } from './util';

describe('util', () => {
  it('says how long ago', () => {
    const now = Date.UTC(2026, 11, 5, 12);
    expect(ago(now - 10_000, now)).toBe('just now');
    expect(ago(now - 5 * 60_000, now)).toBe('5 min ago');
    expect(ago(now - 3 * 3600_000, now)).toBe('3 h ago');
    expect(ago(now - 30 * 3600_000, now)).toBe('yesterday');
  });
  it('sizes and times', () => {
    expect(bytes(500)).toBe('500 B');
    expect(bytes(2048)).toBe('2 KB');
    expect(bytes(3 << 20)).toBe('3.0 MB');
    expect(secs(1234)).toBe('1.2 s');
    expect(secs(45600)).toBe('46 s');
  });
});
