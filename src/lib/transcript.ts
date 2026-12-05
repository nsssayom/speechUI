/** Transcription results: whatever the server answered, made into text, subtitles or JSON on this side. */

export interface Segment { start: number; end: number; text: string; speaker?: string }
export interface Transcription { text: string; language?: string; duration?: number; segments: Segment[]; raw: unknown }

/** Reads a server's answer: OpenAI json/verbose_json/diarized_json, or plain text (text, srt and vtt formats). */
export function readResult(body: string, contentType = ''): Transcription {
  if (contentType.includes('json') || /^\s*[{[]/.test(body)) {
    try {
      const j = JSON.parse(body);
      if (j && typeof j === 'object' && !Array.isArray(j)) {
        const segs: Segment[] = Array.isArray(j.segments)
          ? j.segments
              .filter((s: Segment) => s && typeof s.text === 'string' && Number.isFinite(s.start) && Number.isFinite(s.end))
              .map((s: Segment) => ({ start: s.start, end: s.end, text: s.text.trim(), ...(s.speaker != null ? { speaker: String(s.speaker) } : {}) }))
          : [];
        return { text: String(j.text ?? ''), language: j.language ?? undefined, duration: Number.isFinite(j.duration) ? j.duration : undefined, segments: segs, raw: j };
      }
    } catch { /* not JSON after all */ }
  }
  return { text: body.trim(), segments: [], raw: body };
}

const pad = (n: number, w = 2) => String(n).padStart(w, '0');
/** 3725.5 → "01:02:05,500" (SRT) or "01:02:05.500" (VTT) */
export function stamp(secs: number, sep: ',' | '.' = ','): string {
  const ms = Math.max(0, Math.round(secs * 1000));
  return `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)}${sep}${pad(ms % 1000, 3)}`;
}
/** 65.2 → "1:05" */
export function clock(secs: number): string {
  const s = Math.max(0, Math.floor(secs));
  return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${Math.floor(s / 60)}:${pad(s % 60)}`;
}

/** Subtitle cues: the segments, or one cue for the whole text when the server gave none. */
function cues(t: Transcription): Segment[] {
  if (t.segments.length) return t.segments;
  return t.text ? [{ start: 0, end: t.duration ?? 0, text: t.text }] : [];
}
const line = (s: Segment) => (s.speaker ? `${s.speaker}: ${s.text}` : s.text);

export function toSrt(t: Transcription): string {
  return cues(t).map((s, i) => `${i + 1}\n${stamp(s.start)} --> ${stamp(s.end)}\n${line(s)}\n`).join('\n');
}
export function toVtt(t: Transcription): string {
  return 'WEBVTT\n\n' + cues(t).map((s) => `${stamp(s.start, '.')} --> ${stamp(s.end, '.')}\n${line(s)}\n`).join('\n');
}
export function toText(t: Transcription): string {
  const speakers = t.segments.some((s) => s.speaker);
  return speakers ? t.segments.map(line).join('\n') : t.text;
}

export const EXPORTS = [
  { id: 'txt', label: 'Text', mime: 'text/plain' },
  { id: 'srt', label: 'SRT', mime: 'application/x-subrip' },
  { id: 'vtt', label: 'WebVTT', mime: 'text/vtt' },
  { id: 'json', label: 'JSON', mime: 'application/json' },
] as const;
export type ExportId = (typeof EXPORTS)[number]['id'];

export function exportAs(t: Transcription, id: ExportId): string {
  if (id === 'srt') return toSrt(t);
  if (id === 'vtt') return toVtt(t);
  if (id === 'json') return JSON.stringify(t.raw, null, 2);
  return toText(t);
}
