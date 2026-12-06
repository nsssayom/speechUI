/** The speech request: what the form holds, the /v1/audio/speech body it becomes, and the same call as curl. */

export type VoiceKind = 'builtin' | 'saved' | 'describe' | 'clone';
export interface Clip { b64: string; name: string; secs: number }
export interface SavedVoice {
  id: string;
  name: string;
  type: 'clone' | 'design';
  prompt: string;
  transcript: string;
  language: string;
  secs: number;
  created_at: number;
}
export type ParamKey = 'speed' | 'temperature' | 'top_p' | 'top_k' | 'repetition_penalty' | 'max_tokens' | 'cfg_scale' | 'ddpm_steps';
export interface SpeechForm {
  text: string;
  model: string;
  kind: VoiceKind;
  voice: string;
  saved: string;
  describe: string;
  clip: Clip | null;
  transcript: string;
  style: string;
  language: string;
  format: string;
  stream: boolean;
  params: Partial<Record<ParamKey, number>>;
}

export const FORMATS = [
  { id: 'mp3', label: 'MP3', mime: 'audio/mpeg', ext: 'mp3' },
  { id: 'wav', label: 'WAV', mime: 'audio/wav', ext: 'wav' },
  { id: 'opus', label: 'Opus', mime: 'audio/ogg', ext: 'ogg' },
  { id: 'aac', label: 'AAC', mime: 'audio/aac', ext: 'aac' },
  { id: 'flac', label: 'FLAC', mime: 'audio/flac', ext: 'flac' },
  { id: 'pcm', label: 'PCM', mime: 'audio/pcm', ext: 'pcm' },
] as const;

/** Codes the request may name; "" leaves it to the model (most read the text's language themselves). */
export const LANGUAGES = [
  ['', 'Automatic'], ['en', 'English'], ['zh', 'Chinese'], ['ja', 'Japanese'], ['ko', 'Korean'], ['de', 'German'], ['fr', 'French'],
  ['es', 'Spanish'], ['it', 'Italian'], ['pt', 'Portuguese'], ['ru', 'Russian'], ['ar', 'Arabic'], ['hi', 'Hindi'], ['bn', 'Bengali'],
  ['nl', 'Dutch'], ['pl', 'Polish'], ['tr', 'Turkish'], ['uk', 'Ukrainian'], ['vi', 'Vietnamese'], ['id', 'Indonesian'], ['th', 'Thai'],
] as const;

/** What a model accepts, where it is known; any other model gets every option, and its server says what it refuses.
 *  Ming-3.0's preset voices have a fixed delivery (it refuses a style with one), and it speaks English and Chinese, plus
 *  Japanese, Korean, German, French and Spanish when the language is named. Other codes it ignores.
 *  Ming-3.0 works in a 512-position window per piece of text: the clip it clones from (12.5 a second), the clip's words, the
 *  piece, and the speech it makes. Measured with one 30 s clone cut shorter (2026-12-05): 10-20 s spoke cleanly (WER ~0.05,
 *  no loops in 27 runs); the whole 30 s looped and dropped words (WER 0.27). So it clones from at most 20 s. */
export interface ModelTraits { styleWithVoice: boolean; languages: readonly string[] | null; maxRefSecs: number }
export function traitsOf(model: string): ModelTraits {
  if (/ming/i.test(model)) return { styleWithVoice: false, languages: ['en', 'zh', 'ja', 'ko', 'de', 'fr', 'es'], maxRefSecs: 20 };
  return { styleWithVoice: true, languages: null, maxRefSecs: 30 };
}

/** The longest clip a model clones from well, within what the server takes. */
export const refSecsFor = (model: string, serverMax = 60) => Math.min(traitsOf(model).maxRefSecs, serverMax);
/** A little over the limit is the same clip: lengths are rounded where they are shown and stored. */
export const tooLong = (secs: number, model: string, serverMax = 60) => secs > refSecsFor(model, serverMax) + 0.5;

/** The language choices for a model: Automatic plus the ones it speaks. */
export function languagesFor(model: string): (typeof LANGUAGES)[number][] {
  const known = traitsOf(model).languages;
  return LANGUAGES.filter(([id]) => !id || !known || known.includes(id));
}

/** Qwen3-ASR's languages, from its config (support_languages). It matches the language by these names; a code it does not know
 *  reaches it as is, so for this model the name is sent. */
const QWEN3_ASR = ['English', 'Arabic', 'Cantonese', 'Chinese', 'Czech', 'Danish', 'Dutch', 'Filipino', 'Finnish', 'French', 'German', 'Greek',
  'Hindi', 'Hungarian', 'Indonesian', 'Italian', 'Japanese', 'Korean', 'Macedonian', 'Malay', 'Persian', 'Polish', 'Portuguese', 'Romanian',
  'Russian', 'Spanish', 'Swedish', 'Thai', 'Turkish', 'Vietnamese'] as const;

/** The language choices for transcribing with a model, as [value sent, label]: the first is "detect it". */
export function heardLanguagesFor(model: string): (readonly [string, string])[] {
  if (/qwen3[-_]?asr/i.test(model)) return [['', 'Automatic'], ...QWEN3_ASR.map((n) => [n, n] as const)];
  return [...LANGUAGES];
}

/** True when a style would go with a preset voice the model will not restyle. */
export const styleBlocked = (f: SpeechForm) => f.kind === 'builtin' && !!f.voice && !traitsOf(f.model).styleWithVoice;

/** Generation settings. Unset means the model's own default; a model that has no such setting ignores it. */
/** `start` only places the slider: nothing is sent until it is moved. */
export const PARAMS: { key: ParamKey; label: string; min: number; max: number; step: number; start: number; hint: string }[] = [
  { key: 'speed', label: 'Speed', min: 0.25, max: 4, step: 0.05, start: 1, hint: 'How fast it talks. Some models ignore it.' },
  { key: 'temperature', label: 'Temperature', min: 0, max: 2, step: 0.05, start: 0.7, hint: 'Higher varies the delivery more from take to take.' },
  { key: 'top_p', label: 'Top P', min: 0, max: 1, step: 0.01, start: 1, hint: 'Samples only from the likeliest sounds that add up to this share.' },
  { key: 'top_k', label: 'Top K', min: 1, max: 200, step: 1, start: 50, hint: 'Samples only from this many of the likeliest sounds.' },
  { key: 'repetition_penalty', label: 'Repetition penalty', min: 1, max: 2, step: 0.01, start: 1, hint: 'Above 1 discourages stuck, repeated sounds.' },
  { key: 'max_tokens', label: 'Length cap', min: 50, max: 4000, step: 50, start: 1000, hint: 'Most audio steps for each piece of the text.' },
  { key: 'cfg_scale', label: 'Guidance', min: 0, max: 10, step: 0.5, start: 2, hint: 'How closely it follows the text and the voice (diffusion models).' },
  { key: 'ddpm_steps', label: 'Steps', min: 1, max: 100, step: 1, start: 10, hint: 'Refinement steps per sound (diffusion models): more is slower.' },
];

export function blankForm(): SpeechForm {
  return { text: '', model: '', kind: 'builtin', voice: '', saved: '', describe: '', clip: null, transcript: '', style: '', language: '',
           format: 'mp3', stream: false, params: {} };
}

/** English voices first (US_/UK_/en- names), then the rest. */
export function groupVoices(voices: string[]): { label: string; voices: string[] }[] {
  const en = voices.filter((v) => /^(US|UK|en)[_-]|^(af|am|bf|bm)_/i.test(v));
  const other = voices.filter((v) => !en.includes(v));
  if (!en.length) return other.length ? [{ label: 'Voices', voices: other }] : [];
  return [{ label: 'English', voices: en }, { label: 'Other languages', voices: other }].filter((g) => g.voices.length);
}
export const voiceLabel = (v: string) => v.replace(/_/g, ' ');

/** True when the stream can play while it is made: only WAV arrives in pieces a browser can play. */
export const canStream = (f: SpeechForm) => f.format === 'wav';

/** The request body, or an Error saying what is missing. */
export function buildRequest(f: SpeechForm, maxChars = 4096): Record<string, unknown> {
  if (!f.text.trim()) throw new Error('Write something to say.');
  if (f.text.length > maxChars) throw new Error(`That is ${f.text.length.toLocaleString()} characters; the limit is ${maxChars.toLocaleString()}.`);
  if (!f.model) throw new Error('Choose a speech model.');
  const r: Record<string, unknown> = { model: f.model, input: f.text };
  const style = f.style.trim();
  if (f.kind === 'builtin') {
    if (f.voice) r.voice = f.voice;
    if (style && !styleBlocked(f)) r.instructions = style;
  } else if (f.kind === 'saved') {
    if (!f.saved) throw new Error('Choose a saved voice.');
    r.voice = { id: f.saved };
    if (style) r.instructions = style;
  } else if (f.kind === 'describe') {
    if (!f.describe.trim()) throw new Error('Describe the voice you want.');
    r.instructions = f.describe.trim();          // the description is the whole style: the Style field is not shown here
  } else {
    if (!f.clip) throw new Error('Add a clip of the voice to clone.');
    if (!f.transcript.trim()) throw new Error('Add what the clip says: the model needs it to clone the voice.');
    if (tooLong(f.clip.secs, f.model)) throw new Error(`The clip is ${Math.round(f.clip.secs)} s; ${f.model} clones well from at most ${refSecsFor(f.model)} s. Add the clip again to shorten it.`);
    r.ref_audio = f.clip.b64;
    r.ref_text = f.transcript.trim();
    if (style) r.instructions = style;
  }
  if (f.language && languagesFor(f.model).some(([id]) => id === f.language)) r.language = f.language;
  r.response_format = f.format;
  if (f.stream && canStream(f)) r.stream = true;
  for (const p of PARAMS) {
    const v = f.params[p.key];
    if (v != null && Number.isFinite(v)) r[p.key] = v;
  }
  return r;
}

/** The same request as a curl command against an OpenAI-style API. A saved voice is spelled out as the fields it stands for:
 *  the API itself does not know this app's saved voices. */
export function curlFor(req: Record<string, unknown>, baseUrl: string, saved?: SavedVoice | null): string {
  const shown: Record<string, unknown> = { ...req };
  if (shown.ref_audio) shown.ref_audio = '<the clip as base64>';
  if (saved && typeof shown.voice === 'object') {
    delete shown.voice;
    if (saved.type === 'clone') {
      shown.ref_audio = `<${saved.name}'s sample as base64>`;
      shown.ref_text = saved.transcript;
    }
    const style = [saved.prompt, typeof req.instructions === 'string' ? req.instructions : ''].filter(Boolean).join(' ');
    if (style) shown.instructions = style;
    else delete shown.instructions;
    if (saved.language && !shown.language) shown.language = saved.language;
  }
  const ext = FORMATS.find((x) => x.id === req.response_format)?.ext ?? 'mp3';
  const body = JSON.stringify(shown, null, 2).replace(/'/g, "'\\''");
  return `curl ${baseUrl.replace(/\/$/, '')}/audio/speech \\\n  -H "Authorization: Bearer $API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -o speech.${ext} \\\n  -d '${body}'`;
}

/** Which models speak and which listen: the server's model type when it gives one, else the name. */
export function kindOfModel(m: { id: string; model_type?: string; type?: string }): 'tts' | 'stt' | null {
  const t = (m.model_type ?? m.type ?? '').toLowerCase();
  if (t === 'audio_tts' || t === 'tts' || t === 'text-to-speech') return 'tts';
  if (t === 'audio_stt' || t === 'stt' || t === 'asr' || t === 'speech-to-text') return 'stt';
  if (t && t !== 'model') return null;
  if (/whisper|transcri|asr|stt|parakeet|canary|sensevoice|voxtral/i.test(m.id)) return 'stt';
  if (/tts|speech|kokoro|orpheus|chatterbox|xtts|piper|bark|sesame|csm|dia|ming|zonos|f5|spark|voice/i.test(m.id)) return 'tts';
  return null;
}
