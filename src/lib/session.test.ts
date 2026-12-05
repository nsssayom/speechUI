import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from './http';
import { withCsrf } from './csrf';
import { parseMe, retryAfterSeconds, session } from './session.svelte';

const json = (body: unknown, init: ResponseInit = {}) => new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' }, ...init });
const me = (o: object) => json(o);
const SIGN_IN = () => json({ error: { message: 'sign in required' } }, { status: 401 });

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal('fetch', fetchMock);
  session.apply(null);
  session.phase = 'loading';
});
afterEach(() => vi.unstubAllGlobals());

describe('the /api/auth/me state machine', () => {
  it('accounts off: no sign-in, no menu', async () => {
    fetchMock.mockResolvedValueOnce(me({ auth: false, sso: false, user: null }));
    expect(await session.check()).toBe('off');
    expect(session.gated).toBe(false);
  });
  it('accounts on, no session: signed out (gated)', async () => {
    fetchMock.mockResolvedValueOnce(me({ auth: true, sso: true, user: null }));
    expect(await session.check()).toBe('out');
    expect(session.gated).toBe(true);
    expect(session.sso).toBe(true);
  });
  it('signed in: user and role are kept', async () => {
    fetchMock.mockResolvedValueOnce(me({ auth: true, sso: false, user: { name: 'ann', role: 'admin' } }));
    expect(await session.check()).toBe('in');
    expect(session.user).toEqual({ name: 'ann', role: 'admin' });
    expect(session.gated).toBe(false);
  });
  it('a server without accounts (404, HTML, offline) counts as off', async () => {
    fetchMock.mockResolvedValueOnce(new Response('nope', { status: 404 }));
    expect(await session.check()).toBe('off');
    fetchMock.mockResolvedValueOnce(new Response('<html>', { headers: { 'Content-Type': 'text/html' } }));
    expect(await session.check()).toBe('off');
    fetchMock.mockRejectedValueOnce(new TypeError('offline'));
    expect(await session.check()).toBe('off');
  });
  it('parseMe rejects shapes that are not the answer', () => {
    expect(parseMe(null)).toBeNull();
    expect(parseMe({ auth: 'yes' })).toBeNull();
    expect(parseMe({ auth: false, user: { name: 'x', role: 'y' } })?.user).toBeNull();
  });
  it('session expiry: signed in, then a 401 "sign in required" moves to expired and keeps the name', async () => {
    session.apply({ auth: true, sso: false, user: { name: 'ann', role: 'admin' } });
    fetchMock.mockResolvedValueOnce(SIGN_IN());
    const r = await apiFetch('/api/history');
    expect(r.status).toBe(401);
    expect(session.phase).toBe('expired');
    expect(session.gated).toBe(true);
    expect(session.lastName).toBe('ann');
  });
  it('login moves out to in; logout moves in to out', async () => {
    session.apply({ auth: true, sso: false, user: null });
    fetchMock.mockResolvedValueOnce(json({ user: { name: 'ann', role: 'admin' } }));
    expect(await session.login(' ann ', 'pw')).toEqual({ ok: true });
    expect(session.phase).toBe('in');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ name: 'ann', password: 'pw' });
    fetchMock.mockResolvedValueOnce(json({ ok: true }));
    await session.logout();
    expect(session.phase).toBe('out');
  });
  it('wrong credentials stay signed out with a clear kind', async () => {
    session.apply({ auth: true, sso: false, user: null });
    fetchMock.mockResolvedValueOnce(json({ error: { message: 'bad' } }, { status: 401 }));
    const r = await session.login('ann', 'x');
    expect(r).toMatchObject({ ok: false, kind: 'wrong' });
    expect(session.phase).toBe('out');
  });
  it('a throttled login reports the wait from Retry-After', async () => {
    session.apply({ auth: true, sso: false, user: null });
    fetchMock.mockResolvedValueOnce(json({ error: { message: 'too many attempts; try again in 17 s' } }, { status: 429, headers: { 'Retry-After': '17' } }));
    expect(await session.login('ann', 'x')).toMatchObject({ ok: false, kind: 'throttled', retryAfter: 17 });
  });
  it('password change: short passwords never reach the server, 403 is the current password', async () => {
    expect(await session.changePassword('old', 'short')).toMatchObject({ ok: false });
    expect(fetchMock).not.toHaveBeenCalled();
    fetchMock.mockResolvedValueOnce(json({ error: { message: 'x' } }, { status: 403 }));
    expect(await session.changePassword('old', 'a long enough password')).toEqual({ ok: false, message: 'The current password is wrong.' });
    fetchMock.mockResolvedValueOnce(json({ ok: true }));
    expect(await session.changePassword('old', 'a long enough password')).toEqual({ ok: true });
  });
});

describe('X-SUI header', () => {
  const h = (init?: RequestInit, url = '/api/history') => new Headers(withCsrf(url, init).headers).get('X-SUI');
  it('is sent on writes to our own server', () => {
    expect(h({ method: 'POST' })).toBe('1');
    expect(h({ method: 'delete' })).toBe('1');
    expect(h({ method: 'POST', headers: { 'Content-Type': 'application/json' } })).toBe('1');
    expect(h({ method: 'POST', body: 'x', headers: { 'X-Filename': 'a' } }, '/tools/convert')).toBe('1');
  });
  it('is not sent on reads', () => {
    expect(h()).toBeNull();
    expect(h({ method: 'GET' })).toBeNull();
    expect(h({ method: 'HEAD' })).toBeNull();
  });
  it('is not sent to a direct endpoint on another origin (it would force a CORS preflight)', () => {
    expect(h({ method: 'POST' }, 'http://127.0.0.1:8080/v1/systemone')).toBeNull();
    expect(h({ method: 'POST' }, '//evil.example/x')).toBeNull();
  });
  it('apiFetch passes it through to fetch', async () => {
    fetchMock.mockResolvedValueOnce(json({}));
    await apiFetch('/api/history', { method: 'POST', body: '{}' });
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get('X-SUI')).toBe('1');
  });
});

describe('401 handling', () => {
  it('routes to sign-in once; further 401s are quiet and nothing loops', async () => {
    session.apply({ auth: true, sso: false, user: { name: 'ann', role: 'user' } });
    const spy = vi.spyOn(session, 'expire');
    fetchMock.mockImplementation(async () => SIGN_IN());
    await Promise.all([apiFetch('/api/history'), apiFetch('/api/tools'), apiFetch('/api/endpoints')]);
    expect(session.phase).toBe('expired');
    expect(fetchMock).toHaveBeenCalledTimes(3); // no retries
    expect(spy.mock.results.filter((r) => r.value === true)).toHaveLength(1);
    spy.mockRestore();
  });
  it('a model endpoint refusing its own key (proxied 401) is not a session expiry', async () => {
    session.apply({ auth: true, sso: false, user: { name: 'ann', role: 'user' } });
    fetchMock.mockResolvedValueOnce(json({ error: { message: 'Invalid API key' } }, { status: 401 }));
    await apiFetch('/proxy/local/v1/models');
    expect(session.phase).toBe('in');
  });
  it('with accounts off, a 401 changes nothing', async () => {
    session.apply({ auth: false, sso: false, user: null });
    fetchMock.mockResolvedValueOnce(SIGN_IN());
    await apiFetch('/api/history');
    expect(session.phase).toBe('off');
  });
  it('a 401 from another origin is ignored', async () => {
    session.apply({ auth: true, sso: false, user: { name: 'ann', role: 'user' } });
    fetchMock.mockResolvedValueOnce(SIGN_IN());
    await apiFetch('http://127.0.0.1:8080/v1/models');
    expect(session.phase).toBe('in');
  });
});

describe('throttle countdown', () => {
  it('reads seconds, dates and the message, within sane bounds', () => {
    expect(retryAfterSeconds('12')).toBe(12);
    expect(retryAfterSeconds(' 7 ')).toBe(7);
    expect(retryAfterSeconds('Wed, 21 Oct 2026 07:28:30 GMT', '', Date.parse('Wed, 21 Oct 2026 07:28:00 GMT'))).toBe(30);
    expect(retryAfterSeconds(null, 'too many attempts; try again in 45 s')).toBe(45);
    expect(retryAfterSeconds(null)).toBe(30);
    expect(retryAfterSeconds('0')).toBe(1);
    expect(retryAfterSeconds('999999')).toBe(3600);
    expect(retryAfterSeconds('garbage')).toBe(30);
  });
});

describe('automatic single sign-on', () => {
  let store: Record<string, string>;
  let assign: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    store = {};
    assign = vi.fn();
    vi.stubGlobal('sessionStorage', { getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => (store[k] = v), removeItem: (k: string) => delete store[k] });
    vi.stubGlobal('location', { assign, pathname: '/', search: '', hash: '' });
    session.apply({ auth: true, sso: true, user: null });
  });
  it('goes straight to the identity provider when signed out', () => {
    expect(session.autoSignIn(1_000_000)).toBe(true);
    expect(assign).toHaveBeenCalledWith('/auth/login?next=%2F');
  });
  it('does not loop: not twice within 30 seconds', () => {
    expect(session.autoSignIn(1_000_000)).toBe(true);
    expect(session.autoSignIn(1_010_000)).toBe(false);
    expect(session.autoSignIn(1_040_000)).toBe(true);
    expect(assign).toHaveBeenCalledTimes(2);
  });
  it('stays on the button after an explicit sign-out, until the button is pressed', async () => {
    fetchMock.mockResolvedValueOnce(json({ ok: true }));
    await session.logout();
    expect(session.autoSignIn(1_000_000)).toBe(false);
    expect(assign).not.toHaveBeenCalled();
    session.ssoLogin();
    expect(assign).toHaveBeenCalledTimes(1);
    expect(store['sui-signed-out']).toBeUndefined();
  });
  it('never fires for built-in accounts, accounts off, or a signed-in user', () => {
    session.apply({ auth: true, sso: false, user: null });
    expect(session.autoSignIn()).toBe(false);
    session.apply({ auth: false, sso: false, user: null });
    expect(session.autoSignIn()).toBe(false);
    session.apply({ auth: true, sso: true, user: { name: 'a', role: 'user' } });
    expect(session.autoSignIn()).toBe(false);
  });
  it('without storage there is no loop guard, so it does nothing', () => {
    vi.stubGlobal('sessionStorage', { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); }, removeItem: () => { throw new Error('blocked'); } });
    expect(session.autoSignIn()).toBe(false);
  });
});

