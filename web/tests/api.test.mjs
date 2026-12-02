import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { readFile, readdir } from 'node:fs/promises';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const cwd = fileURLToPath(new URL('..', import.meta.url));
let base;
const callId = 'b9d24002-7248-4477-9c38-acb01b7239b1';
const controlSecret = 'control-fixture-secret-'.repeat(3);
const password = 'password-fixture-secret-'.repeat(3);
const sessionSecret = 'session-fixture-secret-'.repeat(3);
test(
  'Next auth and call proxy enforce origin, csrf, owner and safe responses',
  { timeout: 30000 },
  async () => {
    const seen = [];
    let recordingCause = 'decoder_timeout';
    const backend = createServer(async (req, res) => {
      seen.push({ path: req.url, method: req.method, headers: req.headers });
      res.setHeader('content-type', 'application/json');
      res.end(
        JSON.stringify(
          req.url.endsWith('/token')
            ? {
                serverUrl: 'ws://127.0.0.1:7880',
                participantToken: 'fixture-jwt',
                internal_secret: 'do-not-forward',
              }
            : {
                call_id: callId,
                state: 'preparing',
                capture: 'starting',
                delivery: 'waiting_capture',
                recording_cause: recordingCause,
                trace_url: req.url.endsWith('/end')
                  ? 'https://evil.test/traces'
                  : 'http://localhost:3000/project/lab/traces/fixture',
                internal_secret: 'do-not-forward',
              }
        )
      );
    });
    await new Promise((resolve, reject) => {
      backend.once('error', reject);
      backend.listen(0, '127.0.0.1', resolve);
    });
    const reserve = createServer();
    await new Promise((resolve) => reserve.listen(0, '127.0.0.1', resolve));
    const webPort = reserve.address().port;
    await new Promise((resolve) => reserve.close(resolve));
    base = `http://127.0.0.1:${webPort}`;
    const child = spawn(
      process.execPath,
      [
        'node_modules/next/dist/bin/next',
        'start',
        '--hostname',
        '127.0.0.1',
        '--port',
        String(webPort),
      ],
      {
        cwd,
        env: {
          ...process.env,
          NEXT_TELEMETRY_DISABLED: '1',
          ANITA_WEB_ORIGIN: base,
          ANITA_ROOMS_CONTROL_URL: `http://127.0.0.1:${backend.address().port}`,
          ANITA_ROOMS_CONTROL_SECRET: controlSecret,
          ANITA_WEB_PASSWORD: password,
          ANITA_WEB_SESSION_SECRET: sessionSecret,
        },
        stdio: 'ignore',
      }
    );
    try {
      let ready = false;
      for (let i = 0; i < 100; i++) {
        try {
          if ((await fetch(base)).ok) {
            ready = true;
            break;
          }
        } catch {}
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
      assert.equal(ready, true, 'Next must start');
      const request = (path, opts = {}) =>
        fetch(base + path, { ...opts, signal: AbortSignal.timeout(5000) });
      assert.equal((await request(`/api/calls/${callId}`)).status, 401);
      assert.equal(
        (await request('/api/auth', { headers: { origin: 'http://evil.test' } })).status,
        403
      );
      let response = await request('/api/auth');
      let auth = await response.json();
      let cookie = response.headers.get('set-cookie').split(';')[0];
      assert.equal(auth.authenticated, false);
      assert.match(response.headers.get('set-cookie'), /HttpOnly/i);
      assert.match(response.headers.get('set-cookie'), /SameSite=strict/i);
      const post = (path, body = {}, extra = {}) =>
        request(path, {
          method: 'POST',
          headers: {
            cookie,
            origin: base,
            'x-anita-csrf': auth.csrf,
            'content-type': 'application/json',
            ...extra,
          },
          body: JSON.stringify(body),
        });
      assert.equal((await post('/api/auth', { password }, { 'x-anita-csrf': 'bad' })).status, 403);
      response = await post('/api/auth', { password });
      assert.equal(response.status, 200);
      const previousCookie = cookie;
      cookie = response.headers.get('set-cookie').split(';')[0];
      auth = await response.json();
      assert.notEqual(cookie, previousCookie);
      assert.equal(
        (await post('/api/calls', {}, { 'Idempotency-Key': callId, origin: 'http://evil.test' }))
          .status,
        403
      );
      assert.equal(
        (await post('/api/calls', {}, { 'Idempotency-Key': callId, 'x-anita-csrf': 'bad' })).status,
        403
      );
      assert.equal(
        (await post('/api/calls', { room_name: 'chosen' }, { 'Idempotency-Key': callId })).status,
        400
      );
      response = await post(
        '/api/calls',
        {},
        { 'Idempotency-Key': callId, 'X-Anita-Owner': 'forged' }
      );
      assert.equal(response.status, 200);
      const state = await response.json();
      assert.deepEqual(Object.keys(state).sort(), [
        'call_id',
        'capture',
        'delivery',
        'recording_cause',
        'state',
        'trace_url',
      ]);
      assert.equal(state.recording_cause, 'decoder_timeout');
      assert.equal(seen.length, 1);
      assert.equal(seen[0].headers['x-anita-control'], controlSecret);
      assert.match(seen[0].headers['x-anita-owner'], /^[a-f0-9]{64}$/);
      assert.notEqual(seen[0].headers['x-anita-owner'], 'forged');
      response = await post(`/api/calls/${callId}/token`);
      assert.deepEqual(await response.json(), {
        serverUrl: 'ws://127.0.0.1:7880',
        participantToken: 'fixture-jwt',
      });
      assert.equal((await post(`/api/calls/${callId}/admin`)).status, 404);
      response = await request(`/api/calls/${callId}`, { headers: { cookie } });
      assert.equal(response.status, 200);
      assert.equal(response.headers.get('cache-control'), 'no-store');
      for (const invalid of [
        'persona@example.com',
        'user 3001234567',
        'decoder_timeout_2',
        'a'.repeat(65),
        '',
        null,
        { secret: 'hidden' },
      ]) {
        recordingCause = invalid;
        const filtered = await (
          await request(`/api/calls/${callId}`, { headers: { cookie } })
        ).json();
        assert.equal(
          Object.hasOwn(filtered, 'recording_cause'),
          false,
          'unsafe recording cause omitted'
        );
      }
      recordingCause = 'a'.repeat(64);
      assert.equal(
        (await (await request(`/api/calls/${callId}`, { headers: { cookie } })).json())
          .recording_cause,
        recordingCause
      );

      response = await post(`/api/calls/${callId}/end`);
      assert.equal(response.status, 200);
      assert.equal(seen.at(-1).path, `/calls/${callId}/end`);
      assert.equal((await response.json()).trace_url, undefined);
      const owner = seen[0].headers['x-anita-owner'];
      assert.ok(seen.every((req) => req.headers['x-anita-owner'] === owner));
      async function scan(dir) {
        for (const item of await readdir(dir, { withFileTypes: true })) {
          const path = `${dir}/${item.name}`;
          if (item.isDirectory()) await scan(path);
          else if (item.name.endsWith('.js')) {
            const content = await readFile(path, 'utf8');
            for (const value of [password, sessionSecret, controlSecret])
              assert.equal(
                content.includes(value),
                false,
                'server credential absent from client bundle'
              );
          }
        }
      }
      await scan(`${cwd}/.next/static`);
    } finally {
      if (child.exitCode === null && child.signalCode === null) {
        child.kill('SIGTERM');
        await Promise.race([
          once(child, 'exit'),
          new Promise((resolve) => setTimeout(resolve, 3000)),
        ]);
        if (child.exitCode === null && child.signalCode === null) {
          child.kill('SIGKILL');
          await once(child, 'exit');
        }
      }
      backend.closeAllConnections();
      await new Promise((resolve) => backend.close(resolve));
    }
  }
);
