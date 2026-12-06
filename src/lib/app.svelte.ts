import { check, getJSON } from './api';
import { apiFetch } from './http';
import { blankForm, kindOfModel, type SavedVoice, type SpeechForm } from './speech';

export type Route = 'speak' | 'voices' | 'transcribe';
export const ROUTES: { id: Route; label: string }[] = [
  { id: 'speak', label: 'Speak' }, { id: 'voices', label: 'Voices' }, { id: 'transcribe', label: 'Transcribe' },
];

export interface Limits { max_chars: number; max_upload: number; max_sample: number; min_secs: number; max_secs: number; max_voices: number }
export interface Config { endpoints: { name: string; url: string; key: boolean }[]; history: boolean; api: string | null; limits: Limits }
export interface Take {
  id: number; t: number; endpoint: string; model: string; voice: string; text: string; chars: number;
  format: string; mime: string; ms: number; secs: number | null; bytes: number;
  /** a take made while history is off lives only in this tab */
  url?: string;
}
export interface TranscriptRow { id: number; t: number; endpoint: string; model: string; name: string; secs: number | null; ms: number; text: string; chars: number }
export interface TranscribeForm { model: string; language: string; prompt: string; temperature: number | null; format: string; words: boolean }

const DEFAULT_LIMITS: Limits = { max_chars: 4096, max_upload: 25 << 20, max_sample: 10 << 20, min_secs: 3, max_secs: 60, max_voices: 50 };

function load<T>(key: string, fallback: T): T {
  try {
    const v = localStorage.getItem(key);
    return v == null ? fallback : { ...(fallback as object), ...JSON.parse(v) } as T;
  } catch {
    return fallback;
  }
}
function loadStr(key: string, fallback: string): string {
  try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}
function store(key: string, v: unknown): void {
  try { localStorage.setItem(key, typeof v === 'string' ? v : JSON.stringify(v)); } catch { /* storage blocked or full */ }
}
const routeOf = (h: string): Route => (ROUTES.find((r) => `#/${r.id}` === h)?.id ?? 'speak');

class App {
  route = $state<Route>(typeof location === 'undefined' ? 'speak' : routeOf(location.hash));
  config = $state<Config | null>(null);
  endpoint = $state(loadStr('sui.endpoint', ''));
  models = $state<{ id: string; kind: 'tts' | 'stt' | null }[]>([]);
  status = $state<'' | 'ok' | 'bad' | 'busy'>('');
  statusText = $state('');
  voices = $state<Record<string, string[]>>({});
  saved = $state<SavedVoice[]>([]);
  takes = $state<Take[]>([]);
  transcripts = $state<TranscriptRow[]>([]);
  form = $state<SpeechForm>({ ...blankForm(), ...load<Partial<SpeechForm>>('sui.speech', {}), clip: null, transcript: '' });
  tform = $state<TranscribeForm>(load('sui.transcribe', { model: '', language: '', prompt: '', temperature: null, format: 'json', words: false }));
  theme = $state<'system' | 'light' | 'dark'>(loadStr('sui.theme', 'system') as 'system' | 'light' | 'dark');
  toastText = $state('');
  private toastTimer: ReturnType<typeof setTimeout> | null = null;

  limits = $derived(this.config?.limits ?? DEFAULT_LIMITS);
  history = $derived(!!this.config?.history);
  tts = $derived(this.models.filter((m) => m.kind === 'tts').map((m) => m.id));
  stt = $derived(this.models.filter((m) => m.kind === 'stt').map((m) => m.id));
  /** base of the public API for code snippets: the configured one, else the endpoint itself */
  apiBase = $derived(this.config?.api ?? `${this.config?.endpoints.find((e) => e.name === this.endpoint)?.url ?? 'http://127.0.0.1:8000'}/v1`);

  constructor() {
    if (typeof window === 'undefined') return;
    addEventListener('hashchange', () => (this.route = routeOf(location.hash)));
    this.applyTheme();
    $effect.root(() => {
      $effect(() => {
        const { clip, transcript, ...keep } = this.form;     // a one-off clip is not kept between visits
        void clip; void transcript;
        store('sui.speech', keep);
      });
      $effect(() => store('sui.transcribe', this.tform));
    });
  }

  go(r: Route): void {
    if (location.hash !== `#/${r}`) location.hash = `#/${r}`;
    this.route = r;
  }

  proxy(path: string): string {
    return `/proxy/${encodeURIComponent(this.endpoint)}/${path}`;
  }

  async init(): Promise<void> {
    try {
      this.config = await getJSON<Config>('/api/config');
    } catch (e) {
      this.status = 'bad';
      this.statusText = e instanceof Error ? e.message : String(e);
      return;
    }
    const names = this.config.endpoints.map((e) => e.name);
    if (!names.includes(this.endpoint)) this.endpoint = names[0] ?? '';
    await Promise.all([this.loadModels(), this.loadSaved(), this.loadTakes(), this.loadTranscripts()]);
  }

  async setEndpoint(name: string): Promise<void> {
    this.endpoint = name;
    store('sui.endpoint', name);
    this.voices = {};
    await this.loadModels();
  }

  async loadModels(): Promise<void> {
    if (!this.endpoint) {
      this.status = 'bad';
      this.statusText = 'No endpoint is configured: start the server with --endpoint NAME=URL.';
      return;
    }
    this.status = 'busy';
    try {
      const r = await getJSON<{ data: { id: string; model_type?: string; type?: string }[] }>(this.proxy('v1/models'));
      const all = (r.data ?? []).map((m) => ({ id: m.id, kind: kindOfModel(m) }));
      // a server whose models say nothing about what they do: offer every one both ways
      this.models = all.some((m) => m.kind) ? all
        : [...all.map((m) => ({ id: m.id, kind: 'tts' as const })), ...all.map((m) => ({ id: m.id, kind: 'stt' as const }))];
      this.status = 'ok';
      this.statusText = '';
      if (!this.tts.includes(this.form.model)) this.form.model = this.tts[0] ?? '';
      if (!this.stt.includes(this.tform.model)) this.tform.model = this.stt[0] ?? '';
      if (this.form.model) await this.loadVoices(this.form.model);
    } catch (e) {
      this.models = [];
      this.status = 'bad';
      this.statusText = e instanceof Error ? e.message : String(e);
    }
  }

  /** The model's built-in voices. Only an answer is kept: a failed ask is tried again next time, and nothing is asked before
   *  the endpoint is known (a view asks on mount, before `init` has picked it). An answer for an endpoint left meanwhile is dropped. */
  async loadVoices(model: string): Promise<string[]> {
    if (this.voices[model]) return this.voices[model];
    const endpoint = this.endpoint;
    if (!endpoint || !model) return [];
    let list: string[];
    try {
      const r = await getJSON<{ voices?: unknown[]; data?: unknown[] }>(this.proxy(`v1/audio/voices?model=${encodeURIComponent(model)}`));
      list = ((r.voices ?? r.data ?? []) as unknown[])
        .map((v) => (typeof v === 'string' ? v : (v as { id?: string; name?: string })?.id ?? (v as { name?: string })?.name ?? ''))
        .filter(Boolean);
    } catch {
      return [];                                   // a server without a voices list: the voice is typed instead
    }
    if (endpoint !== this.endpoint) return list;
    this.voices = { ...this.voices, [model]: list };
    if (model === this.form.model && list.length && !list.includes(this.form.voice)) this.form.voice = list[0];
    return list;
  }

  /** What a clip says, written by the transcription model (not kept in history); "" when there is no such model. */
  async transcribeWav(wav: Uint8Array): Promise<string> {
    const model = this.stt[0];
    if (!model) return '';
    const fd = new FormData();
    fd.append('file', new Blob([wav as BlobPart], { type: 'audio/wav' }), 'clip.wav');
    fd.append('model', model);
    const r = await check(await apiFetch(this.proxy('v1/audio/transcriptions'), { method: 'POST', body: fd, headers: { 'X-Keep': '0' } }));
    const j = await r.json().catch(() => ({}));
    return String(j.text ?? '').trim();
  }

  async loadSaved(): Promise<void> {
    if (!this.history) return;
    try {
      this.saved = (await getJSON<{ data: SavedVoice[] }>('/api/voices')).data;
    } catch { /* shown where it matters */ }
    if (this.form.kind === 'saved' && !this.saved.some((v) => v.id === this.form.saved)) this.form.saved = this.saved[0]?.id ?? '';
  }

  async loadTakes(q = ''): Promise<void> {
    if (!this.history) return;
    try {
      this.takes = await getJSON<Take[]>(`/api/takes${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    } catch { /* keep what is shown */ }
  }

  async loadTranscripts(q = ''): Promise<void> {
    if (!this.history) return;
    try {
      this.transcripts = await getJSON<TranscriptRow[]>(`/api/transcripts${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    } catch { /* keep what is shown */ }
  }

  useVoice(v: SavedVoice): void {
    this.form.kind = 'saved';
    this.form.saved = v.id;
    this.go('speak');
  }

  /** The form survives a sign-in round trip through localStorage already; nothing else to keep. */
  stashDraft(): void {}

  reset(): void {
    this.saved = [];
    this.takes = [];
    this.transcripts = [];
  }

  applyTheme(): void {
    const el = document.documentElement;
    if (this.theme === 'system') delete el.dataset.theme;
    else el.dataset.theme = this.theme;
    store('sui.theme', this.theme);
  }

  get dark(): boolean {
    return this.theme === 'system' ? matchMedia('(prefers-color-scheme: dark)').matches : this.theme === 'dark';
  }

  toggleTheme(): void {
    this.theme = this.dark ? 'light' : 'dark';
    this.applyTheme();
  }

  toast(text: string): void {
    this.toastText = text;
    if (this.toastTimer) clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => (this.toastText = ''), 2600);
  }
}

export const app = new App();
