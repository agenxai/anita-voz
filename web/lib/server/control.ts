import { NextRequest, NextResponse } from 'next/server';
import {
  COOKIE,
  checkCsrf,
  checkOrigin,
  decodeSession,
  opaqueOwner,
  readLimited,
  secret,
  validCallId,
} from './security.mjs';

export function json(body: unknown, status = 200) {
  return NextResponse.json(body, {
    status,
    headers: { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' },
  });
}
/** State projection: diagnostic codes never relay arbitrary backend error text. */
export function safePublicCall(data: Record<string, unknown>): Record<string, unknown> {
  const keys = [
    'call_id',
    'state',
    'call_state',
    'capture',
    'capture_state',
    'delivery',
    'delivery_state',
    'conversation_id',
    'trace_id',
    'recording_id',
    'cause',
    'created_at',
    'updated_at',
  ];
  const safe = Object.fromEntries(
    keys
      .filter((key) => typeof data[key] === 'string' || data[key] === null)
      .map((key) => [key, data[key]])
  );
  if (typeof data.recording_cause === 'string' && /^[a-z_]{1,64}$/.test(data.recording_cause))
    safe.recording_cause = data.recording_cause;
  if (typeof data.trace_url === 'string') {
    try {
      const trace = new URL(data.trace_url);
      if (
        trace.protocol === 'http:' &&
        ['localhost', '127.0.0.1'].includes(trace.hostname) &&
        trace.port === '3000' &&
        !trace.username &&
        !trace.password
      )
        safe.trace_url = trace.href;
    } catch {
      /* Omit invalid links. */
    }
  }
  return safe;
}
export async function control(request: NextRequest, id?: string, action?: string) {
  try {
    if (!checkOrigin(request, request.method !== 'GET'))
      return json({ error: 'origin_denied' }, 403);
    const session = decodeSession(request.cookies.get(COOKIE)?.value);
    if (!session?.authenticated) return json({ error: 'authentication_required' }, 401);
    if (request.method !== 'GET' && !checkCsrf(request, session))
      return json({ error: 'csrf_denied' }, 403);
    if ((id && !validCallId(id)) || (action && !['token', 'end'].includes(action)))
      return json({ error: 'not_found' }, 404);
    if (Number(request.headers.get('content-length') || 0) > 1024)
      return json({ error: 'request_too_large' }, 413);
    if (request.method === 'POST') {
      const body = await readLimited(request);
      if (body) {
        let parsed;
        try {
          parsed = JSON.parse(body);
        } catch {
          return json({ error: 'invalid_request' }, 400);
        }
        if (
          !parsed ||
          typeof parsed !== 'object' ||
          Array.isArray(parsed) ||
          Object.keys(parsed).length
        )
          return json({ error: 'invalid_request' }, 400);
      }
    }
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      'X-Anita-Control': secret('ANITA_ROOMS_CONTROL_SECRET'),
      'X-Anita-Owner': opaqueOwner(session),
    };
    if (!id) {
      const key = request.headers.get('idempotency-key') || '';
      if (!validCallId(key)) return json({ error: 'invalid_idempotency_key' }, 400);
      headers['Idempotency-Key'] = key;
    }
    const endpoint = new URL(process.env.ANITA_ROOMS_CONTROL_URL || 'http://127.0.0.1:3005');
    if (
      endpoint.protocol !== 'http:' ||
      endpoint.hostname !== '127.0.0.1' ||
      endpoint.username ||
      endpoint.password ||
      endpoint.pathname !== '/' ||
      endpoint.search ||
      endpoint.hash
    )
      return json({ error: 'configuration_unavailable' }, 503);
    const response = await fetch(
      `${endpoint.origin}/calls${id ? `/${id}` : ''}${action ? `/${action}` : ''}`,
      {
        method: request.method,
        headers,
        ...(request.method === 'POST' ? { body: '{}' } : {}),
        cache: 'no-store',
        signal: AbortSignal.timeout(10000),
      }
    );
    // The control API owns safe state serialization. Never relay arbitrary error bodies.
    if (!response.ok)
      return json(
        {
          error:
            response.status === 404
              ? 'not_found'
              : response.status === 409
                ? 'call_unavailable'
                : 'control_unavailable',
        },
        [404, 409, 429].includes(response.status) ? response.status : 503
      );
    const data = await response.json();
    const safe =
      action === 'token'
        ? Object.fromEntries(
            ['serverUrl', 'participantToken']
              .filter((key) => typeof data[key] === 'string')
              .map((key) => [key, data[key]])
          )
        : safePublicCall(data);
    return json(safe, response.status);
  } catch {
    return json({ error: 'control_unavailable' }, 503);
  }
}
