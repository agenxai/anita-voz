import { createHmac, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto';

export const COOKIE = 'anita_session';
export const SESSION_SECONDS = 8 * 60 * 60;
export function secret(name) {
  const value = process.env[name];
  if (!value || value.length < 32) throw new Error('configuration_unavailable');
  return value;
}
export function equal(a, b) {
  const aa = Buffer.from(a ?? ''),
    bb = Buffer.from(b ?? '');
  return aa.length === bb.length && timingSafeEqual(aa, bb);
}
export function newSession(authenticated = false) {
  return {
    owner: randomUUID(),
    csrf: randomBytes(32).toString('hex'),
    authenticated,
    exp: Math.floor(Date.now() / 1000) + SESSION_SECONDS,
  };
}
export function encodeSession(session) {
  const data = Buffer.from(JSON.stringify(session)).toString('base64url');
  return `${data}.${createHmac('sha256', secret('ANITA_WEB_SESSION_SECRET')).update(data).digest('base64url')}`;
}
export function decodeSession(value) {
  if (!value || value.length > 2048) return null;
  const [data, signature, extra] = value.split('.');
  if (extra || !data || !signature) return null;
  const expected = createHmac('sha256', secret('ANITA_WEB_SESSION_SECRET'))
    .update(data)
    .digest('base64url');
  if (!equal(signature, expected)) return null;
  try {
    const session = JSON.parse(Buffer.from(data, 'base64url').toString());
    if (
      !/^[0-9a-f-]{36}$/.test(session.owner) ||
      !/^[0-9a-f]{64}$/.test(session.csrf) ||
      typeof session.authenticated !== 'boolean' ||
      !Number.isInteger(session.exp) ||
      session.exp <= Date.now() / 1000
    )
      return null;
    return session;
  } catch {
    return null;
  }
}
export function checkOrigin(request, mutation = false) {
  const host = request.headers.get('host');
  const allowed = (process.env.ANITA_WEB_ORIGIN || 'http://localhost:3004,http://127.0.0.1:3004')
    .split(',')
    .map((value) => new URL(value.trim()));
  const configured = allowed.find((url) => url.host === host);
  if (!configured || request.headers.get('sec-fetch-site') === 'cross-site') return false;
  const origin = request.headers.get('origin');
  if (mutation && origin !== configured.origin) return false;
  return !origin || origin === configured.origin;
}
export function checkCsrf(request, session) {
  return !!session && equal(request.headers.get('x-anita-csrf'), session.csrf);
}
export function opaqueOwner(session) {
  return createHmac('sha256', secret('ANITA_WEB_SESSION_SECRET'))
    .update(`owner:${session.owner}`)
    .digest('hex');
}
export function validCallId(value) {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}
export async function readLimited(request, limit = 1024) {
  if (!request.body) return '';
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) {
        await reader.cancel();
        throw new Error('request_too_large');
      }
      chunks.push(Buffer.from(value));
    }
    return Buffer.concat(chunks).toString('utf8');
  } finally {
    reader.releaseLock();
  }
}
