import { describe, expect, it } from 'vitest';
import { blankForm, buildRequest, curlFor, groupVoices, kindOfModel, heardLanguagesFor, languagesFor, refSecsFor, styleBlocked, tooLong, type SavedVoice, type SpeechForm } from './speech';

const form = (o: Partial<SpeechForm>): SpeechForm => ({ ...blankForm(), text: 'Hi', model: 'tts', ...o });

describe('speech request', () => {
  it('says what is missing', () => {
    expect(() => buildRequest(form({ text: ' ' }))).toThrow(/Write something/);
    expect(() => buildRequest(form({ text: 'x'.repeat(11) }), 10)).toThrow(/11 characters; the limit is 10/);
    expect(() => buildRequest(form({ model: '' }))).toThrow(/model/);
    expect(() => buildRequest(form({ kind: 'saved' }))).toThrow(/saved voice/);
    expect(() => buildRequest(form({ kind: 'describe' }))).toThrow(/Describe/);
    expect(() => buildRequest(form({ kind: 'clone' }))).toThrow(/clip/);
    expect(() => buildRequest(form({ kind: 'clone', clip: { b64: 'AA', name: 'a', secs: 5 } }))).toThrow(/what the clip says/);
  });
  it('builds each kind of voice', () => {
    expect(buildRequest(form({ voice: 'US_Emma', style: ' Calm ' }))).toEqual({ model: 'tts', input: 'Hi', voice: 'US_Emma', instructions: 'Calm', response_format: 'mp3' });
    expect(buildRequest(form({ kind: 'saved', saved: 'voice_1' })).voice).toEqual({ id: 'voice_1' });
    expect(buildRequest(form({ kind: 'describe', describe: 'Old man.', style: 'Slowly.' })).instructions).toBe('Old man.');   // Style is hidden there
    expect(buildRequest(form({ kind: 'clone', clip: { b64: 'AA', name: 'a', secs: 5 }, transcript: 'words' }))).toMatchObject({ ref_audio: 'AA', ref_text: 'words' });
  });
  it('sends only the settings that are set, and streams only WAV', () => {
    const r = buildRequest(form({ params: { temperature: 0.7, cfg_scale: 3, top_k: undefined }, language: 'fr', format: 'wav', stream: true }));
    expect(r).toMatchObject({ temperature: 0.7, cfg_scale: 3, language: 'fr', stream: true, response_format: 'wav' });
    expect('top_k' in r).toBe(false);
    expect('stream' in buildRequest(form({ format: 'mp3', stream: true }))).toBe(false);
  });
  it('spells a saved voice out in curl and hides clips', () => {
    const saved: SavedVoice = { id: 'voice_1', name: 'Grandpa', type: 'clone', prompt: 'Warm.', transcript: 'it said this', language: 'en', secs: 5, created_at: 0 };
    const c = curlFor(buildRequest(form({ kind: 'saved', saved: 'voice_1', style: "Don't rush." })), 'https://api.example/v1/', saved);
    expect(c).toContain('https://api.example/v1/audio/speech');
    expect(c).toContain("<Grandpa'\\''s sample as base64>");
    expect(c).toContain('"ref_text": "it said this"');
    expect(c).toContain("Warm. Don'\\''t rush.");
    expect(c).not.toContain('voice_1');
    expect(curlFor(buildRequest(form({ kind: 'clone', clip: { b64: 'SECRET', name: 'a', secs: 5 }, transcript: 'w' })), 'x')).not.toContain('SECRET');
  });
  it('groups voices and sorts models', () => {
    expect(groupVoices(['US_Emma', '灵小安', 'UK_George'])).toEqual([{ label: 'English', voices: ['US_Emma', 'UK_George'] }, { label: 'Other languages', voices: ['灵小安'] }]);
    expect(groupVoices(['alloy', 'nova'])).toEqual([{ label: 'Voices', voices: ['alloy', 'nova'] }]);
    expect(kindOfModel({ id: 'ming-tts', model_type: 'audio_tts' })).toBe('tts');
    expect(kindOfModel({ id: 'qwen3-asr', model_type: 'audio_stt' })).toBe('stt');
    expect(kindOfModel({ id: 'qwen4', model_type: 'vlm' })).toBeNull();
    expect(kindOfModel({ id: 'whisper-1' })).toBe('stt');
    expect(kindOfModel({ id: 'gpt-4o-mini-tts' })).toBe('tts');
    expect(kindOfModel({ id: 'llama-3' })).toBeNull();
  });
});

describe('model traits', () => {
  const ming = (o: Partial<SpeechForm>) => form({ model: 'ming-tts', ...o });
  it('drops a remembered style that Ming would refuse with a preset voice, so a voice change still speaks', () => {
    for (const voice of ['US_Emma', 'UK_George', '灵小安']) {
      expect(styleBlocked(ming({ voice, style: 'Cheerful' }))).toBe(true);
      expect(buildRequest(ming({ voice, style: 'Cheerful' }))).toEqual({ model: 'ming-tts', input: 'Hi', voice, response_format: 'mp3' });
    }
  });
  it('keeps the style where Ming takes it: clones, saved voices, and other models', () => {
    expect(buildRequest(ming({ kind: 'clone', clip: { b64: 'AA', name: 'a', secs: 5 }, transcript: 'w', style: 'Calm' })).instructions).toBe('Calm');
    expect(buildRequest(ming({ kind: 'saved', saved: 'voice_1', style: 'Calm' })).instructions).toBe('Calm');
    expect(buildRequest(form({ voice: 'af_heart', style: 'Calm' })).instructions).toBe('Calm');
  });
  it('offers only the languages a known model speaks, and sends no other', () => {
    expect(languagesFor('ming-tts').map(([id]) => id)).toEqual(['', 'en', 'zh', 'ja', 'ko', 'de', 'fr', 'es']);
    expect(languagesFor('kokoro').length).toBeGreaterThan(8);
    expect('language' in buildRequest(ming({ voice: 'US_Emma', language: 'bn' }))).toBe(false);
    expect(buildRequest(ming({ voice: 'US_Emma', language: 'ja' })).language).toBe('ja');
  });
});

describe('transcription languages', () => {
  it('lists the 30 Qwen3-ASR languages by the names it matches, and no others', () => {
    const l = heardLanguagesFor('qwen3-asr');
    expect(l.length).toBe(31);
    expect(l[0]).toEqual(['', 'Automatic']);
    expect(l.map(([id]) => id)).toContain('Cantonese');
    expect(l.some(([, n]) => /bengali|bangla/i.test(n))).toBe(false);
  });
  it('keeps the general list for a model it does not know', () => {
    expect(heardLanguagesFor('whisper-large-v3').map(([id]) => id)).toContain('bn');
  });
});

describe('clips to clone from', () => {
  const clip = (secs: number) => ({ b64: 'AA', name: 'a', secs });
  it('keeps Ming-3.0 to the 20 s it clones from well, and others to 30', () => {
    expect(refSecsFor('ming-tts')).toBe(20);
    expect(refSecsFor('ming-tts', 10)).toBe(10);
    expect(refSecsFor('kokoro')).toBe(30);
    expect(tooLong(30, 'ming-tts')).toBe(true);
    expect(tooLong(20.3, 'ming-tts')).toBe(false);
  });
  it('refuses a clip that would loop, before it is sent', () => {
    expect(() => buildRequest(form({ model: 'ming-tts', kind: 'clone', clip: clip(30), transcript: 'w' }))).toThrow(/at most 20 s/);
    expect(buildRequest(form({ model: 'ming-tts', kind: 'clone', clip: clip(19.6), transcript: 'w' })).ref_text).toBe('w');
  });
});
