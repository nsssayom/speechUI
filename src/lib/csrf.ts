/** Header the server wants on every non-GET request to itself once accounts are on. A cross-site page cannot add it. */
export const CSRF_HEADER = 'X-SUI';

const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);

/** True for the speechUI server's own paths ("/api/…"), false for a direct endpoint on another origin. */
export function isLocal(url: string): boolean {
  if (url.startsWith('/')) return !url.startsWith('//');
  try {
    return typeof location !== 'undefined' && new URL(url).origin === location.origin;
  } catch {
    return false;
  }
}

/** The request init with `X-SUI: 1` added when it is a write to our own server. Direct endpoints are left alone: an extra header would force a CORS preflight. */
export function withCsrf(url: string, init: RequestInit = {}): RequestInit {
  const method = (init.method ?? 'GET').toUpperCase();
  if (SAFE.has(method) || !isLocal(url)) return init;
  const headers = new Headers(init.headers);
  headers.set(CSRF_HEADER, '1');
  return { ...init, headers };
}
