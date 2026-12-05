import { withCsrf, isLocal } from './csrf';
import { saysSignIn, session } from './session.svelte';

/** fetch for everything speechUI sends: adds the CSRF header to writes to its own server, and turns "sign in required" into the sign-in screen (once). */
export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(url, withCsrf(url, init));
  if (res.status === 401 && isLocal(url) && (await saysSignIn(res))) session.expire();
  return res;
}
