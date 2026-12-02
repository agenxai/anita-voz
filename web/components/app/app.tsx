'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ConnectionState,
  type LocalAudioTrack,
  RoomEvent,
  TokenSource,
  Track,
  createLocalAudioTrack,
} from 'livekit-client';
import { useAgent, useSession, useSessionMessages } from '@livekit/components-react';
import { AgentAudioVisualizerBar } from '@/components/agents-ui/agent-audio-visualizer-bar';
import { AgentSessionProvider } from '@/components/agents-ui/agent-session-provider';
import { StartAudioButton } from '@/components/agents-ui/start-audio-button';
import { Button } from '@/components/ui/button';
import { stopLocalTracks } from '@/lib/hangup';

type Call = {
  call_id: string;
  state?: string;
  call_state?: string;
  capture?: string;
  capture_state?: string;
  delivery?: string;
  delivery_state?: string;
  trace_id?: string;
  trace_url?: string;
  cause?: string;
  recording_cause?: string;
};
function recordingFailureText(code?: string) {
  if (!code || !/^[a-z_]{1,64}$/.test(code)) return null;
  const messages: Record<string, string> = {
    decoder_timeout: 'El procesamiento del audio agotó el tiempo de espera.',
    normalization_failed: 'No se pudo preparar el archivo de audio.',
    normalized_incomplete: 'El archivo de audio quedó incompleto.',
    original_missing: 'No se encontró el archivo de audio original.',
    missing_trace: 'No se encontró la conversación de destino.',
    upload_failed: 'No se pudo publicar el audio.',
    cancelled: 'La publicación del audio fue cancelada.',
  };
  return messages[code] || `Referencia de revisión: ${code}`;
}
async function api(
  path: string,
  csrf: string,
  method = 'GET',
  body?: unknown,
  headers?: Record<string, string>
) {
  const response = await fetch(path, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-Anita-CSRF': csrf, ...headers },
    ...(method === 'POST' ? { body: JSON.stringify(body || {}) } : {}),
    signal: AbortSignal.timeout(12000),
  });
  if (!response.ok) throw new Error('No fue posible completar la solicitud.');
  return response.json();
}
export function App() {
  const [csrf, setCsrf] = useState('');
  const [authenticated, setAuthenticated] = useState(false);
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [call, setCall] = useState<Call | null>(null);
  const creating = useRef(false);
  const intention = useRef<string | null>(null);
  useEffect(() => {
    api('/api/auth', '')
      .then((data) => {
        setCsrf(data.csrf);
        setAuthenticated(data.authenticated);
      })
      .catch(() => setError('Configure el acceso local para continuar.'));
  }, []);
  async function login(event: React.FormEvent) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      const data = await api('/api/auth', csrf, 'POST', { password });
      setCsrf(data.csrf);
      setAuthenticated(data.authenticated);
      setPassword('');
    } catch {
      setError('Acceso no disponible. Revise la contraseña o espere un minuto.');
    } finally {
      setBusy(false);
    }
  }
  async function start() {
    if (creating.current) return;
    creating.current = true;
    setBusy(true);
    setError('');
    try {
      intention.current ||= crypto.randomUUID();
      setCall(await api('/api/calls', csrf, 'POST', {}, { 'Idempotency-Key': intention.current }));
      intention.current = null;
    } catch {
      setError('No se pudo preparar la llamada. Puede volver a intentarlo.');
    } finally {
      creating.current = false;
      setBusy(false);
    }
  }
  return (
    <main className="shell">
      <header>
        <span className="eyebrow">LABORATORIO DE VOZ</span>
        <h1>Converse con Anita</h1>
        <p>Una conversación cercana para entender su necesidad.</p>
      </header>
      {!authenticated ? (
        <form onSubmit={login} className="card">
          <label htmlFor="password">Contraseña de acceso local</label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
          <Button disabled={busy || !csrf}>Entrar</Button>
        </form>
      ) : call ? (
        <CallSession key={call.call_id} initial={call} csrf={csrf} onNew={() => setCall(null)} />
      ) : (
        <section className="card">
          <p>
            Se conservarán el audio original de ambas voces y la transcripción. Pueden contener
            datos personales.
          </p>
          <p className="muted">El micrófono se abre únicamente al iniciar.</p>
          <Button onClick={start} disabled={busy}>
            {busy ? 'Preparando…' : 'Hablar con Anita'}
          </Button>
        </section>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <footer>Transporte local · LiveKit Agents</footer>
    </main>
  );
}
function CallSession({ initial, csrf, onNew }: { initial: Call; csrf: string; onNew: () => void }) {
  // A mounted component and fresh TokenSource per new call; never cache another room's JWT.
  const tokenSource = useMemo(() => {
    // SDK session.end refreshes tokens; a fixed, per-call source avoids an extra
    // token request during terminal disconnect. Reconnection retains this room.
    let credentials: ReturnType<typeof api> | null = null;
    return TokenSource.literal(
      () => (credentials ||= api(`/api/calls/${initial.call_id}/token`, csrf, 'POST'))
    );
  }, [initial.call_id, csrf]);
  const session = useSession(tokenSource);
  return (
    <AgentSessionProvider session={session}>
      <Conversation session={session} initial={initial} csrf={csrf} onNew={onNew} />
      <StartAudioButton label="Activar sonido" className="mt-3" />
    </AgentSessionProvider>
  );
}
function Conversation({
  session,
  initial,
  csrf,
  onNew,
}: {
  session: ReturnType<typeof useSession>;
  initial: Call;
  csrf: string;
  onNew: () => void;
}) {
  const [call, setCall] = useState(initial);
  const [ended, setEnded] = useState(false);
  const [error, setError] = useState('');
  const [muted, setMuted] = useState(false);
  const started = useRef(false);
  const closed = useRef(false);
  const connecting = useRef(new AbortController());
  const localAudio = useRef<LocalAudioTrack | null>(null);
  const { messages } = useSessionMessages(session);
  const agent = useAgent();
  const state = call.call_state || call.state || 'preparing';
  const delivery = call.delivery_state || call.delivery || 'waiting_capture';
  const capture = call.capture_state || call.capture || 'starting';
  const stopDevices = useCallback(() => {
    stopLocalTracks(session.room, localAudio.current || undefined);
  }, [session.room]);
  const hangup = useCallback(() => {
    if (closed.current) return;
    closed.current = true;
    connecting.current.abort();
    stopDevices();
    void session.room.disconnect().catch(() => {});
    setEnded(true);
    void api(`/api/calls/${initial.call_id}/end`, csrf, 'POST').catch(() =>
      setError('La conexión local terminó. El servidor comprobará el cierre pendiente.')
    );
  }, [session.room, initial.call_id, csrf, stopDevices]);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void session
      .start({
        signal: connecting.current.signal,
        tracks: {
          microphone: { enabled: false },
          camera: { enabled: false },
          screenShare: { enabled: false },
        },
      })
      .then(async () => {
        if (closed.current) {
          void session.room.disconnect().catch(() => {});
          return;
        }
        // Retain the track before publication so Colgar can stop a microphone
        // even while publishTrack is waiting on the network.
        const track = await createLocalAudioTrack();
        localAudio.current = track;
        if (closed.current) {
          stopDevices();
          return;
        }
        await session.room.localParticipant.publishTrack(track, {
          source: Track.Source.Microphone,
        });
        if (closed.current) stopDevices();
      })
      .catch(() => {
        if (!closed.current) {
          setError('No se pudo conectar el audio.');
          hangup();
        }
      });
  }, [session, hangup, stopDevices]);
  useEffect(() => {
    const stopLateTrack = () => {
      if (closed.current) stopDevices();
    };
    session.room.on(RoomEvent.LocalTrackPublished, stopLateTrack);
    return () => {
      session.room.off(RoomEvent.LocalTrackPublished, stopLateTrack);
    };
  }, [session.room, stopDevices]);
  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const next = await api(`/api/calls/${initial.call_id}`, csrf);
        if (cancelled) return;
        setCall(next);
        if (['closed', 'failed', 'abandoned'].includes(next.call_state || next.state)) {
          closed.current = true;
          connecting.current.abort();
          stopDevices();
          void session.room.disconnect().catch(() => {});
          setEnded(true);
        }
      } catch {
        if (!cancelled) setError('Estado temporalmente no disponible.');
      }
    };
    void poll();
    const interval = setInterval(poll, 2000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [initial.call_id, csrf, session.room, stopDevices]);
  useEffect(() => {
    const onHide = () => {
      closed.current = true;
      connecting.current.abort();
      stopDevices();
      void session.room.disconnect().catch(() => {});
      void fetch(`/api/calls/${initial.call_id}/end`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Anita-CSRF': csrf },
        body: '{}',
        keepalive: true,
      }).catch(() => {});
    };
    window.addEventListener('pagehide', onHide);
    return () => window.removeEventListener('pagehide', onHide);
  }, [initial.call_id, csrf, session.room, stopDevices]);
  const reconnecting =
    session.connectionState === ConnectionState.Reconnecting ||
    session.connectionState === ConnectionState.SignalReconnecting;
  const label =
    state === 'failed'
      ? 'No se pudo iniciar la llamada'
      : state === 'abandoned'
        ? 'Llamada interrumpida'
        : ended
          ? 'Llamada terminada'
          : reconnecting
            ? 'Reconectando…'
            : state === 'active'
              ? 'En conversación'
              : 'Preparando la grabación…';
  return (
    <section className="card conversation">
      <div className="status" role="status">
        <span className={ended ? 'dot ended' : 'dot'} />
        {label}
      </div>
      <div className="visualizer">
        <AgentAudioVisualizerBar state={agent.state} audioTrack={agent.microphoneTrack} size="md" />
      </div>
      <p className="muted center">
        {ended
          ? 'La publicación del audio continúa después de colgar.'
          : state === 'active'
            ? 'Puede hablar con Anita.'
            : 'Espere antes de hablar.'}
      </p>
      <div className="transcript" role="log" aria-label="Transcripción en vivo">
        {messages.length ? (
          messages.map((message) => (
            <div className={message.from?.isLocal ? 'message user' : 'message'} key={message.id}>
              <strong>{message.from?.isLocal ? 'Usted' : 'Anita'}</strong>
              <p>{message.message}</p>
            </div>
          ))
        ) : (
          <p className="muted">La transcripción aparecerá aquí durante la conversación.</p>
        )}
      </div>
      <div className="controls">
        {!ended ? (
          <>
            <Button
              variant="outline"
              disabled={state !== 'active' || !session.isConnected}
              onClick={() => {
                const track = localAudio.current;
                if (!track) return;
                void (muted ? track.unmute() : track.mute())
                  .then(() => setMuted(!muted))
                  .catch(() => setError('No se pudo cambiar el micrófono.'));
              }}
            >
              {muted ? 'Activar micrófono' : 'Silenciar'}
            </Button>
            <Button variant="destructive" onClick={hangup}>
              Colgar
            </Button>
          </>
        ) : (
          <Button onClick={onNew}>Nueva llamada</Button>
        )}
      </div>
      {['failed', 'abandoned'].includes(state) && (
        <p role="alert" className="error">
          La llamada no pudo continuar. Puede iniciar una nueva.
        </p>
      )}
      <div className="audio-state" role="status">
        Audio:{' '}
        {delivery === 'verified'
          ? 'disponible en Langfuse'
          : ['failed', 'cancelled', 'missing_trace'].includes(delivery) ||
              ['failed', 'missing'].includes(capture)
            ? 'no disponible; requiere revisión'
            : 'pendiente de finalizar y publicar'}
        {capture === 'partial' && ' · grabación parcial'}
        {capture === 'unknown' && ' · captura sin confirmar'}
      </div>
      {delivery === 'failed' && recordingFailureText(call.recording_cause) && (
        <p className="audio-state" role="status">
          {recordingFailureText(call.recording_cause)}
        </p>
      )}
      {call.trace_url && (
        <p className="center">
          <a href={call.trace_url} target="_blank" rel="noopener noreferrer" className="underline">
            Abrir conversación en Langfuse
          </a>
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
