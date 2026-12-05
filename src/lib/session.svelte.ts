import { withCsrf } from './csrf';

/** loading: not asked yet · off: accounts are off · out: signed out · in: signed in · expired: was signed in, the server says no longer */
export type Phase = 'loading' | 'off' | 'out' | 'in' | 'expired';
export interface User {
  name: string;
  role: string;
}
export interface Me {
  auth: boolean;
  sso: boolean;
  user: User | null;
}
export type LoginResult = { ok: true } | { ok: false; kind: 'wrong' | 'throttled' | 'error'; message: string; retryAfter?: number };
export type ChangeResult = { ok: true } | { ok: false; message: string };

export const MIN_PASSWORD = 12;
const SIGNED_OUT = 'sui-signed-out';
const TRIED = 'sui-sso-tried';

/** Reads /api/auth/me. Anything that isn't that answer (static hosting, an older server, no network) means accounts are off. */
export function parseMe(j: unknown): Me | null {
  const m = j as Partial<Me> | null;
  if (!m || typeof m !== 'object' || typeof m.auth !== 'boolean') return null;
  const u = m.user && typeof m.user === 'object' && typeof m.user.name === 'string' ? { name: m.user.name, role: String(m.user.role ?? '') } : null;
  return { auth: m.auth, sso: !!m.sso, user: m.auth ? u : null };
}

/** Seconds to wait from a Retry-After header (a number of seconds or an HTTP date), else from the "try again in N s" message. */
export function retryAfterSeconds(header: string | null | undefined, message = '', now = Date.now()): number {
  const h = (header ?? '').trim();
  let s = NaN;
  if (/^\d+$/.test(h)) s = Number(h);
  else if (h) s = Math.ceil((Date.parse(h) - now) / 1000);
  if (!Number.isFinite(s)) {
    const m = /(\d+)\s*s\b/.exec(message);
    s = m ? Number(m[1]) : 30;
  }
  return Math.min(3600, Math.max(1, s));
}

/** True when a 401 came from the speechUI server itself, not from a model endpoint behind it that refused its own key. */
export async function saysSignIn(res: Response): Promise<boolean> {
  if (res.status !== 401) return false;
  try {
    return (await res.clone().json())?.error?.message === 'sign in required';
  } catch {
    return false;
  }
}

const message = async (res: Response, fallback: string): Promise<string> => {
  try {
    const m = (await res.json())?.error?.message;
    return typeof m === 'string' && m ? m : fallback;
  } catch {
    return fallback;
  }
};

class Session {
  phase = $state<Phase>('loading');
  sso = $state(false);
  user = $state<User | null>(null);
  /** who was signed in last, to prefill the form after an expiry */
  lastName = $state('');
  /** accounts are on and nobody is signed in: the app is replaced by the sign-in screen */
  gated = $derived(this.phase === 'out' || this.phase === 'expired');

  async check(): Promise<Phase> {
    let me: Me | null = null;
    try {
      const r = await fetch('/api/auth/me', { cache: 'no-store' });
      if (r.ok && (r.headers.get('content-type') ?? '').includes('json')) me = parseMe(await r.json());
    } catch {
      /* no server */
    }
    this.apply(me);
    return this.phase;
  }

  apply(me: Me | null): void {
    this.sso = !!me?.sso;
    this.user = me?.user ?? null;
    if (me?.user) this.lastName = me.user.name;
    this.phase = !me || !me.auth ? 'off' : me.user ? 'in' : 'out';
  }

  /** A request answered "sign in required". Only acts once: a signed-out or off state ignores it, so nothing can loop. */
  expire(): boolean {
    if (this.phase !== 'in') return false;
    this.phase = 'expired';
    this.user = null;
    return true;
  }

  async login(name: string, password: string): Promise<LoginResult> {
    let res: Response;
    try {
      res = await fetch('/api/auth/login', { ...withCsrf('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name.trim(), password }) }) });
    } catch {
      return { ok: false, kind: 'error', message: "Can't reach the server." };
    }
    if (res.ok) {
      const u = (await res.json().catch(() => null))?.user;
      this.user = u && typeof u.name === 'string' ? { name: u.name, role: String(u.role ?? '') } : { name: name.trim(), role: '' };
      this.lastName = this.user.name;
      this.phase = 'in';
      return { ok: true };
    }
    if (res.status === 401) return { ok: false, kind: 'wrong', message: 'Wrong name or password.' };
    if (res.status === 429) {
      const msg = await message(res, 'Too many attempts.');
      return { ok: false, kind: 'throttled', message: msg, retryAfter: retryAfterSeconds(res.headers.get('Retry-After'), msg) };
    }
    return { ok: false, kind: 'error', message: await message(res, `Sign-in failed (${res.status}).`) };
  }

  /** Built-in accounts go through the form; with SSO this is a full-page trip to the identity provider and back. */
  ssoLogin(): void {
    try { sessionStorage.removeItem(SIGNED_OUT); } catch { /* storage can be blocked */ }   // a click means "yes, sign me in"
    this.goSso();
  }

  private goSso(): void {
    location.assign(`/auth/login?next=${encodeURIComponent(location.pathname + location.search + location.hash)}`);
  }

  /**
   * With SSO and nobody signed in, go straight to the identity provider (which sends you straight back if you are already signed in there).
   * Not after an explicit sign-out, and not twice within 30 s, so a failed round trip shows the button instead of looping.
   */
  autoSignIn(now = Date.now()): boolean {
    if (!this.sso || !this.gated) return false;
    try {
      if (sessionStorage.getItem(SIGNED_OUT)) return false;
      if (now - Number(sessionStorage.getItem(TRIED) ?? 0) < 30_000) return false;
      sessionStorage.setItem(TRIED, String(now));
    } catch {
      return false; // without storage there is no loop guard, so stay on the button
    }
    this.goSso();
    return true;
  }

  async logout(): Promise<void> {
    try {
      await fetch('/api/auth/logout', withCsrf('/api/auth/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }));
    } catch {
      /* the cookie may outlive this; the next call will say so */
    }
    this.user = null;
    this.lastName = ''; // an explicit sign-out leaves nothing prefilled
    this.phase = 'out';
    try { sessionStorage.setItem(SIGNED_OUT, '1'); } catch { /* storage can be blocked */ }          // and does not sign straight back in
  }

  async changePassword(oldPw: string, newPw: string): Promise<ChangeResult> {
    if (newPw.length < MIN_PASSWORD) return { ok: false, message: `Use at least ${MIN_PASSWORD} characters.` };
    let res: Response;
    try {
      res = await fetch('/api/auth/password', withCsrf('/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ old: oldPw, new: newPw }) }));
    } catch {
      return { ok: false, message: "Can't reach the server." };
    }
    if (res.ok) return { ok: true };
    if (await saysSignIn(res)) {
      this.expire();
      return { ok: false, message: 'Your session expired.' };
    }
    if (res.status === 403) return { ok: false, message: 'The current password is wrong.' };
    return { ok: false, message: await message(res, `Could not change the password (${res.status}).`) };
  }
}

export const session = new Session();
