import { NextRequest } from 'next/server';
import { json } from '@/lib/server/control';
import {
  COOKIE,
  SESSION_SECONDS,
  checkCsrf,
  checkOrigin,
  decodeSession,
  encodeSession,
  equal,
  newSession,
  readLimited,
  secret,
} from '@/lib/server/security.mjs';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
let failures: number[] = [];
function issue(session: ReturnType<typeof newSession>) {
  const response = json({ authenticated: session.authenticated, csrf: session.csrf });
  response.cookies.set(COOKIE, encodeSession(session), {
    httpOnly: true,
    sameSite: 'strict',
    path: '/',
    maxAge: SESSION_SECONDS,
    secure: false,
  });
  return response;
}
export async function GET(request: NextRequest) {
  try {
    if (!checkOrigin(request)) return json({ error: 'origin_denied' }, 403);
    secret('ANITA_WEB_PASSWORD');
    return issue(decodeSession(request.cookies.get(COOKIE)?.value) || newSession());
  } catch {
    return json({ error: 'configuration_unavailable' }, 503);
  }
}
export async function POST(request: NextRequest) {
  try {
    if (!checkOrigin(request, true)) return json({ error: 'origin_denied' }, 403);
    const session = decodeSession(request.cookies.get(COOKIE)?.value);
    if (!checkCsrf(request, session)) return json({ error: 'csrf_denied' }, 403);
    failures = failures.filter((time) => time > Date.now() - 60000);
    if (failures.length >= 10) return json({ error: 'try_later' }, 429);
    const text = await readLimited(request);
    if (text.length > 1024) return json({ error: 'invalid_request' }, 400);
    const { password } = JSON.parse(text);
    if (typeof password !== 'string' || !equal(password, secret('ANITA_WEB_PASSWORD'))) {
      failures.push(Date.now());
      return json({ error: 'invalid_credentials' }, 401);
    }
    // Rotate both owner and CSRF when authenticating; no session fixation.
    return issue(newSession(true));
  } catch {
    return json({ error: 'configuration_unavailable' }, 503);
  }
}
