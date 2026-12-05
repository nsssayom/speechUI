import { apiFetch } from './http';

/** The message in an error response: OpenAI's {error: {message}}, FastAPI's {detail}, or the text itself. */
export async function errorOf(res: Response): Promise<string> {
  const text = await res.text().catch(() => '');
  try {
    const j = JSON.parse(text);
    const m = j?.error?.message ?? j?.detail ?? j?.message;
    if (typeof m === 'string' && m) return m;
    if (Array.isArray(m)) return m.map((d) => (d?.loc ? `${d.loc.slice(1).join('.')}: ` : '') + (d?.msg ?? JSON.stringify(d))).join('; ');
  } catch { /* not JSON */ }
  const short = text.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 300);
  return short || `${res.status} ${res.statusText || 'error'}`;
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function check(res: Response): Promise<Response> {
  if (!res.ok) throw new ApiError(await errorOf(res), res.status);
  return res;
}

export async function getJSON<T>(url: string): Promise<T> {
  return (await check(await apiFetch(url, { cache: 'no-store' }))).json();
}

export async function sendJSON<T>(url: string, method: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) init.headers = { 'Content-Type': 'application/json' };
  if (body !== undefined) init.body = JSON.stringify(body);
  return (await check(await apiFetch(url, init))).json();
}

/** A friendly line for an error that was thrown anywhere. */
export function say(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof DOMException && e.name === 'NotAllowedError') return 'The browser was not allowed to use the microphone.';
  if (e instanceof TypeError && /fetch|network|load/i.test(e.message)) return 'The server could not be reached.';
  return e instanceof Error ? e.message : String(e);
}
