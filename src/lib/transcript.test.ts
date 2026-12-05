import { describe, expect, it } from 'vitest';
import { clock, exportAs, readResult, stamp, toSrt, toText, toVtt } from './transcript';

describe('transcript', () => {
  const j = JSON.stringify({ text: 'Hello there. Bye.', language: 'English', duration: 3.25,
                             segments: [{ start: 0, end: 1.5, text: ' Hello there.' }, { start: 1.5, end: 3.25, text: 'Bye.' }, { bad: 1 }] });
  it('reads JSON results and plain text', () => {
    const t = readResult(j, 'application/json');
    expect(t.text).toBe('Hello there. Bye.'); expect(t.duration).toBe(3.25); expect(t.segments).toHaveLength(2);
    expect(t.segments[0].text).toBe('Hello there.');
    expect(readResult('just words\n', 'text/plain')).toMatchObject({ text: 'just words', segments: [] });
    expect(readResult('{not json', 'text/plain').text).toBe('{not json');
  });
  it('makes subtitles', () => {
    const t = readResult(j);
    expect(toSrt(t)).toBe('1\n00:00:00,000 --> 00:00:01,500\nHello there.\n\n2\n00:00:01,500 --> 00:00:03,250\nBye.\n');
    expect(toVtt(t).startsWith('WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nHello there.\n')).toBe(true);
    expect(toSrt(readResult(JSON.stringify({ text: 'Only text', duration: 2 })))).toBe('1\n00:00:00,000 --> 00:00:02,000\nOnly text\n');
    expect(toSrt(readResult(JSON.stringify({ text: '' })))).toBe('');
  });
  it('labels speakers', () => {
    const t = readResult(JSON.stringify({ text: 'a b', segments: [{ start: 0, end: 1, text: 'a', speaker: 'A' }, { start: 1, end: 2, text: 'b', speaker: 'B' }] }));
    expect(toText(t)).toBe('A: a\nB: b');
    expect(toSrt(t)).toContain('A: a');
  });
  it('formats times', () => {
    expect(stamp(3725.5)).toBe('01:02:05,500');
    expect(stamp(0.0004, '.')).toBe('00:00:00.000');
    expect(clock(65.9)).toBe('1:05');
    expect(clock(3725)).toBe('1:02:05');
    expect(exportAs(readResult(j), 'json')).toContain('"language": "English"');
  });
});
