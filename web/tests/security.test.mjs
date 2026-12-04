import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  checkCsrf,
  checkOrigin,
  decodeSession,
  encodeSession,
  newSession,
  opaqueOwner,
  validCallId,
} from '../lib/server/security.mjs';

process.env.ANITA_WEB_SESSION_SECRET = 'test-session-secret-'.repeat(3);
const request = (headers) => new Request('http://localhost:3004/api/calls', { headers });
test('authenticated cookies are signed, expire, and reject tampering', () => {
  const session = newSession(true);
  const encoded = encodeSession(session);
  assert.deepEqual(decodeSession(encoded), session);
  assert.equal(decodeSession(encoded + 'x'), null);
  assert.equal(decodeSession(encodeSession({ ...session, exp: 1 })), null);
  assert.equal(decodeSession('garbage'), null);
});
test('host, origin and cross-site guards reject spoofing', () => {
  assert.equal(
    checkOrigin(request({ host: 'localhost:3004', origin: 'http://localhost:3004' }), true),
    true
  );
  for (const headers of [
    { host: 'evil.test', origin: 'http://evil.test' },
    { host: 'localhost:3004', origin: 'http://evil.test' },
    { host: 'localhost:3004' },
    { host: 'localhost:3004', origin: 'http://localhost:3004', 'sec-fetch-site': 'cross-site' },
  ])
    assert.equal(checkOrigin(request(headers), true), false);
});
test('csrf and opaque owners are isolated to a signed session', () => {
  const one = newSession(true),
    two = newSession(true);
  assert.equal(checkCsrf(request({ 'x-anita-csrf': one.csrf }), one), true);
  assert.equal(checkCsrf(request({ 'x-anita-csrf': two.csrf }), one), false);
  assert.notEqual(opaqueOwner(one), opaqueOwner(two));
  assert.equal(opaqueOwner(one).length, 64);
});
test('call identifiers cannot inject paths or choose names', () => {
  assert.equal(validCallId('cbb3bfca-eaaa-4e11-a720-eef61f2d386c'), true);
  for (const id of ['../../token', 'room1', '', 'x'.repeat(2000)])
    assert.equal(validCallId(id), false);
});
test('request body size is bounded even without content-length', async () => {
  const { readLimited } = await import('../lib/server/security.mjs');
  assert.equal(
    await readLimited(new Request('http://local', { method: 'POST', body: '{}' })),
    '{}'
  );
  await assert.rejects(
    () => readLimited(new Request('http://local', { method: 'POST', body: 'x'.repeat(2000) })),
    /request_too_large/
  );
});
