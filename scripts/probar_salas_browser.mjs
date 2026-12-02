/** Real UI + synthetic microphone gate. No hardware microphone, Twenty or dialogue logs.
 * Run only after the operator has prepared the memory-CRM AgentServer:
 *   node scripts/probar_salas_browser.mjs --run [--mode normal|abort-end|delay-end|reconnect] [--calls 2]
 * --check validates prerequisites without opening a browser or starting a call.
 * --self-test-reconnect checks fail-closed evidence analysis without a browser/DB.
 * Reconnect mode: after real bidirectional dialogue, read opaque IDs from the
 * isolated fixture DB (SELECT-only), require this to be the sole active room,
 * pause only anita-livekit-server-1 for 12s, unpause it in a finally guard,
 * and require observed RTC disruption, fresh signaling, received media growth,
 * visible reconnect state and unchanged call/job/dispatch/room/CID/trace/RID.
 * No SDK simulateScenario, page reload, room debug globals, /end or new dispatch
 * is used for recovery. A signal-only reconnect is deliberately insufficient.
 * Read-only DB evidence requires .env.rooms-test.local with matching
 * HISTORY_DATABASE_URL and HISTORY_TEST_DATABASE_URL; no migrations or writes.
 * Native getStats/ICE must prove transport loss and recovery. Container restart,
 * AgentServer, Egress, DB and product files are never modified. Requires the
 * operator to reserve this development transport exclusively for the test.
 * Reconnect additionally requires --agent-server-pid PID (operator-provided).
 */
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
const runFile = promisify(execFile);
import {
  chmod,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const requireWeb = createRequire(new URL("../web/package.json", import.meta.url));
const { chromium } = requireWeb("playwright");

process.umask(0o077);
const root = fileURLToPath(new URL("..", import.meta.url));
const args = process.argv.slice(2);
function option(name, fallback) {
  const index = args.indexOf(name);
  return index < 0 ? fallback : args[index + 1];
}
const mode = option("--mode", "normal");
assert.ok(["normal", "abort-end", "delay-end", "reconnect"].includes(mode), "invalid mode");
const callCount = Number(option("--calls", "1"));
assert.ok([1, 2].includes(callCount), "one or two calls only");
if (args.includes('--run') && mode === 'reconnect') {
  const operatorPid = Number(option('--agent-server-pid', '0'));
  assert.ok(Number.isSafeInteger(operatorPid) && operatorPid > 1, 'Reconnect requires --agent-server-pid PID before browser startup');
}
if (args.includes('--self-test-reconnect')) {
  assert.equal(hasReceivedMediaGrowth({ peers: [{ index: 0, audio_packets_received: 10, received_bytes: 200 }] }, { peers: [{ index: 0, audio_packets_received: 10, received_bytes: 200 }] }), false);
  assert.equal(hasReceivedMediaGrowth({ peers: [{ index: 0, audio_packets_received: 10, received_bytes: 200 }] }, { peers: [{ index: 0, audio_packets_received: 11, received_bytes: 250 }] }), true);
  assert.equal(realReconnectObserved({ rtc_disruption_observed: false, signal_reopened: true, received_media_resumed: true }), false);
  assert.equal(realReconnectObserved({ rtc_disruption_observed: true, signal_reopened: true, received_media_resumed: true }), true);
  const identity = Object.fromEntries(['call_id', 'job_id', 'dispatch_id', 'room_sid', 'conversation_id', 'trace_id', 'recording_id', 'root_span_id', 'recording_observation_id'].map(key => [key, key]));
  assert.equal(identityPreserved(identity, { ...identity }), true);
  assert.equal(identityPreserved(identity, { ...identity, job_id: 'another_job' }), false);
  console.log(JSON.stringify({ reconnect_analysis_checks: 6, passed: true, browser_started: false, call_started: false }));
  process.exit(0);
}
const base = "http://127.0.0.1:3004";
const fixture = path.resolve(root, "verificaciones/recordings-solicitud.wav");
const leadSilence = Number(option("--lead-silence", "20"));
assert.ok(
  Number.isInteger(leadSilence) && leadSilence >= 0 && leadSilence <= 30,
  "invalid leading silence",
);
const chrome = process.env.ANITA_TEST_CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const reportFile = path.join(
  root,
  "verificaciones",
  `salas-browser-${new Date().toISOString().replaceAll(":", "-")}-${mode}.json`,
);
const report = {
  schema: 1,
  playwright_version: requireWeb("playwright/package.json").version,
  synthetic: true,
  hardware_microphone: false,
  real_twenty: false,
  mode,
  requested_calls: callCount,
  lead_silence_seconds: leadSilence,
  passed: false,
  calls: [],
  checks: {},
  diagnostics: { page_errors: 0, console_errors: 0, external_requests: 0 },
  started_at: new Date().toISOString(),
};
const envText = await readFile(path.join(root, ".env.rooms.local"), "utf8");
assert.ok(envText.length < 65536, "env file oversized");
let password = /^ANITA_WEB_PASSWORD=(.*)$/m.exec(envText)?.[1]?.trim();
if (password?.startsWith('"') && password.endsWith('"'))
  password = JSON.parse(password);
else if (password?.startsWith("'") && password.endsWith("'"))
  password = password.slice(1, -1);
assert.ok(
  password && password.length >= 32,
  "web password configuration missing",
);
assert.ok((await stat(fixture)).isFile(), "synthetic fixture missing");
assert.ok((await stat(chrome)).isFile(), "Chrome missing");
if (!args.includes("--run")) {
  assert.ok(
    args.includes("--check"),
    "Pass --check, or --run after the synthetic stack is ready.",
  );
  console.log(
    JSON.stringify({
      prerequisites: true,
      browser_started: false,
      call_started: false,
    }),
  );
  process.exit(0);
}
let temporaryFixture;
let browser;
let context;
let page;
let csrf;
let stopping = false;
for (const signal of ["SIGTERM", "SIGINT"])
  process.once(signal, () => {
    stopping = true;
    report.interrupted = true;
    if (page) void page.close().catch(() => {});
  });
let endGate = false;
let interceptCount = 0;
let endRequestCount = 0;
let createRequestCount = 0;
const completed = new Set();
const callIds = new Set();
async function checkpoint() {
  await writeFile(reportFile, JSON.stringify(report, null, 2) + "\n", {
    mode: 0o600,
  });
  await chmod(reportFile, 0o600);
}
async function paddedFixture() {
  if (!leadSilence) return fixture;
  const wav = await readFile(fixture);
  assert.ok(
    wav.length < 10000000 &&
      wav.toString("ascii", 0, 4) === "RIFF" &&
      wav.toString("ascii", 8, 12) === "WAVE",
    "synthetic PCM WAV required",
  );
  let format;
  let dataOffset;
  for (let offset = 12; offset + 8 <= wav.length; ) {
    const kind = wav.toString("ascii", offset, offset + 4),
      size = wav.readUInt32LE(offset + 4);
    assert.ok(offset + 8 + size <= wav.length, "invalid WAV chunk");
    if (kind === "fmt ") format = offset + 8;
    if (kind === "data") {
      dataOffset = offset;
      break;
    }
    offset += 8 + size + (size % 2);
  }
  assert.ok(
    format &&
      dataOffset &&
      wav.readUInt16LE(format) === 1 &&
      wav.readUInt16LE(format + 14) === 16,
    "PCM16 fixture required",
  );
  const rate = wav.readUInt32LE(format + 4),
    align = wav.readUInt16LE(format + 12);
  assert.ok(
    rate >= 8000 && rate <= 48000 && align > 0 && align <= 4,
    "invalid PCM fixture format",
  );
  const silence = Buffer.alloc(rate * align * leadSilence);
  const header = Buffer.from(wav.subarray(0, dataOffset + 8));
  header.writeUInt32LE(
    wav.readUInt32LE(dataOffset + 4) + silence.length,
    dataOffset + 4,
  );
  const output = Buffer.concat([header, silence, wav.subarray(dataOffset + 8)]);
  output.writeUInt32LE(output.length - 8, 4);
  temporaryFixture = await mkdtemp("/private/tmp/anita-browser-fixture-");
  await chmod(temporaryFixture, 0o700);
  const target = path.join(temporaryFixture, "synthetic-padded.wav");
  await writeFile(target, output, { mode: 0o600 });
  return target;
}
const pause = (milliseconds) =>
  new Promise((resolve) => setTimeout(resolve, milliseconds));
function safeState(data) {
  const names = [
    "call_id",
    "state",
    "call_state",
    "capture",
    "capture_state",
    "delivery",
    "delivery_state",
    "cause",
    "conversation_id",
    "trace_id",
    "recording_id",
    "recording_cause",
  ];
  return Object.fromEntries(
    names
      .filter((key) => typeof data?.[key] === "string" || data?.[key] === null)
      .map((key) => [key, data[key]]),
  );
}
async function state(callId) {
  if (stopping) {
    const error = new Error("operator_stop");
    error.name = "AbortError";
    throw error;
  }
  const response = await context.request.get(`${base}/api/calls/${callId}`, {
    timeout: 10000,
  });
  report.diagnostics.last_state_http_status = response.status();
  if (response.status() !== 200) await checkpoint();
  assert.equal(response.status(), 200, "state API unavailable");
  return safeState(await response.json());
}
async function closeCall(callId) {
  if (!csrf) return;
  await context.request.post(`${base}/api/calls/${callId}/end`, {
    headers: { Origin: base, "X-Anita-CSRF": csrf },
    data: {},
    timeout: 10000,
  });
}
async function instrument() {
  await context.addInitScript(() => {
    const fixture = { tracks: [], stopped: [], acquired: [], clickAt: null, peers: [], rtcEvents: [], signalSockets: [], signalEvents: [], uiReconnectingSeen: false };
    const NativePeer = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends NativePeer {
      constructor(...args) {
        super(...args);
        const index = fixture.peers.push(this) - 1;
        const observe = () => fixture.rtcEvents.push({ index, at: performance.now(), connection: this.connectionState, ice: this.iceConnectionState });
        this.addEventListener('connectionstatechange', observe);
        this.addEventListener('iceconnectionstatechange', observe);
      }
    };
    const NativeSocket = window.WebSocket;
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args);
        const url = new URL(args[0], location.href);
        if (['localhost', '127.0.0.1'].includes(url.hostname) && url.port === '7880' && url.pathname.includes('/rtc')) {
          const index = fixture.signalSockets.push(this) - 1;
          this.addEventListener('open', () => fixture.signalEvents.push({ index, at: performance.now(), state: 'open' }));
          this.addEventListener('close', () => fixture.signalEvents.push({ index, at: performance.now(), state: 'closed' }));
        }
      }
    };
    new MutationObserver(() => {
      if (Array.from(document.querySelectorAll('[role="status"]')).some(element => element.textContent.includes('Reconectando'))) fixture.uiReconnectingSeen = true;
    }).observe(document, { subtree: true, childList: true, characterData: true });
    Object.defineProperty(window, "__anitaBrowserFixture", { value: fixture });
    const original = navigator.mediaDevices.getUserMedia.bind(
      navigator.mediaDevices,
    );
    navigator.mediaDevices.getUserMedia = async function (constraints) {
      const stream = await original(constraints);
      for (const track of stream.getTracks()) {
        fixture.tracks.push(track);
        fixture.acquired.push({ kind: track.kind, at: performance.now() });
        const stop = track.stop.bind(track);
        track.stop = function () {
          stop();
          fixture.stopped.push({
            kind: track.kind,
            at: performance.now(),
            state: track.readyState,
          });
        };
      }
      return stream;
    };
    document.addEventListener(
      "click",
      (event) => {
        if (event.target.closest("button")?.textContent.trim() === "Colgar")
          fixture.clickAt = performance.now();
      },
      { capture: true },
    );
  });
}
function hasReceivedMediaGrowth(before, after) {
  return after.peers.some(peer => {
    if (peer.stats_ok === false) return false;
    const previous = before.peers.find(value => value.index === peer.index);
    return previous
      ? previous.stats_ok !== false && (peer.audio_packets_received > previous.audio_packets_received || peer.received_bytes > previous.received_bytes)
      : peer.connection === 'connected' && (peer.audio_packets_received > 0 || peer.received_bytes > 0);
  });
}
function identityPreserved(before, after) {
  return ['call_id', 'job_id', 'dispatch_id', 'room_sid', 'conversation_id', 'trace_id', 'recording_id', 'root_span_id', 'recording_observation_id']
    .every(key => typeof before[key] === 'string' && before[key].length > 0 && before[key] === after[key]);
}
function realReconnectObserved(evidence) {
  // A signaling reconnect alone is insufficient evidence of an RTC interruption.
  return evidence.rtc_disruption_observed && evidence.signal_reopened && evidence.received_media_resumed;
}
async function durableIdentity(callId, exclusive = false) {
  const source = `import asyncio,json,os,sys
from dotenv import load_dotenv
from anita.config import load_environment
load_environment()
load_dotenv('.env.rooms.local',override=True)
load_dotenv('.env.rooms-test.local',override=True)
assert os.environ.get('HISTORY_TEST_DATABASE_URL') and os.environ.get('HISTORY_DATABASE_URL')==os.environ['HISTORY_TEST_DATABASE_URL']
import psycopg
from psycopg.rows import dict_row
with psycopg.connect(os.environ['HISTORY_DATABASE_URL'],connect_timeout=3,options='-c default_transaction_read_only=on -c statement_timeout=3000',row_factory=dict_row) as conn:
    row=conn.execute('SELECT call_id,job_id,dispatch_id,room_sid,conversation_id,trace_id,recording_id FROM anita_rooms.web_calls WHERE call_id=%s',(sys.argv[1],)).fetchone()
    assert row
    extra=conn.execute('SELECT j.egress_id,c.owner FROM anita_rooms.recording_jobs j JOIN anita_rooms.web_calls w USING(call_id) JOIN conversations c ON c.id=w.conversation_id WHERE call_id=%s',(sys.argv[1],)).fetchone()
    assert extra and extra['egress_id']
    row['egress_id']=extra['egress_id']
    row['agent_owner_pid']=str(extra['owner']['pid'])
    os.kill(int(row['agent_owner_pid']),0)
    from pathlib import Path
    from anita.config import get_settings
    manifest_path=Path(get_settings().recording_directory)/str(row['recording_id'])/'manifest.json'
    assert manifest_path.stat().st_size < 65536
    manifest=json.loads(manifest_path.read_text())
    assert all(manifest[key]==str(row[key]) for key in ('call_id','conversation_id','trace_id','recording_id'))
    row['root_span_id']=manifest['parent_span_id']
    row['recording_observation_id']=manifest['observation_id']
    async def egress_status():
        from livekit import api
        from anita.rooms.config import RoomSettings
        settings=RoomSettings.load()
        async with api.LiveKitAPI(settings.url,settings.key,settings.secret) as client:
            infos=await client.egress.list_egress(api.ListEgressRequest(egress_id=row['egress_id']))
            assert len(infos.items)==1
            return str(infos.items[0].status)
    row['egress_status']=asyncio.run(egress_status())
    if sys.argv[2]=='1':
        active=conn.execute("SELECT call_id,room_name FROM anita_rooms.web_calls WHERE state NOT IN ('closed','failed','abandoned')").fetchall()
        assert len(active)==1 and str(active[0]['call_id'])==sys.argv[1], 'other_active_web_call'
        async def only_room():
            from livekit import api
            from anita.rooms.config import RoomSettings
            settings=RoomSettings.load()
            async with api.LiveKitAPI(settings.url,settings.key,settings.secret) as client:
                rooms=await client.room.list_rooms(api.ListRoomsRequest())
                assert len(rooms.rooms)==1 and rooms.rooms[0].name==active[0]['room_name'], 'other_active_room'
        asyncio.run(only_room())
    print(json.dumps({key:str(value) if value is not None else None for key,value in row.items()}))
`;
  const { stdout } = await runFile('uv', ['run', '--frozen', '--offline', 'python', '-c', source, callId, exclusive ? '1' : '0'], { cwd: root, timeout: 10000, maxBuffer: 4096, env: { ...process.env, UV_NO_PROGRESS: '1' } });
  const data = JSON.parse(stdout);
  for (const value of Object.values(data)) assert.ok(typeof value === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(value), 'durable identity must contain only opaque IDs');
  return data;
}
async function rtcSnapshot() {
  return page.evaluate(async () => {
    const fixture = window.__anitaBrowserFixture;
    const peers = [];
    for (const [index, pc] of fixture.peers.entries()) {
      let audio = 0, received = 0, statsOk = true;
      try {
        for (const item of (await pc.getStats()).values()) {
          if (item.type === 'inbound-rtp' && (item.kind === 'audio' || item.mediaType === 'audio')) audio += item.packetsReceived || 0;
          if (item.type === 'candidate-pair' && (item.selected || item.nominated) && item.state === 'succeeded') received += item.bytesReceived || 0;
        }
      } catch { statsOk = false; }
      peers.push({ index, stats_ok: statsOk, connection: pc.connectionState, ice: pc.iceConnectionState, audio_packets_received: audio, received_bytes: received });
    }
    return { at: performance.now(), peers, signal_open_count: fixture.signalEvents.filter(event => event.state === 'open').length, rtc_events: fixture.rtcEvents.slice(), ui_reconnecting_seen: fixture.uiReconnectingSeen };
  });
}
async function reconnectCall(result, callId) {
  result.phase = 'reconnecting';
  await page.evaluate(() => { window.__anitaBrowserFixture.uiReconnectingSeen = false; });
  const agentServerPid = Number(option('--agent-server-pid', '0'));
  assert.ok(Number.isSafeInteger(agentServerPid) && agentServerPid > 1, 'operator AgentServer PID required');
  const agentIdentity = async () => {
    process.kill(agentServerPid, 0);
    const started = (await runFile('ps', ['-o', 'lstart=', '-p', String(agentServerPid)], { timeout: 3000, maxBuffer: 512 })).stdout.trim();
    assert.ok(started, 'AgentServer PID missing');
    return { pid: agentServerPid, started_at: started };
  };
  const reconnect = { method: 'exclusive_livekit_server_container_pause_unpause_and_actual_signal_socket_close', requested_outage_ms: 12000, samples: [], checks: {} };
  result.reconnect = reconnect;
  reconnect.agent_server_before = await agentIdentity();
  reconnect.before_identity = await durableIdentity(callId, true);
  reconnect.exclusive_active_room_verified = true;
  const before = await rtcSnapshot();
  await pause(2200);
  const baseline = await rtcSnapshot();
  reconnect.samples.push({ phase: 'before', ...before }, { phase: 'baseline', ...baseline });
  const baselinePeerIds = new Set(baseline.peers.filter(peer => peer.connection === 'connected' && peer.stats_ok).map(peer => peer.index));
  assert.ok(hasReceivedMediaGrowth(before, baseline), 'RTC baseline did not receive media');
  const endRequestsBefore = endRequestCount;
  const createsBefore = createRequestCount;
  const container = 'anita-livekit-server-1';
  const inspect = async () => {
    const data = JSON.parse((await runFile('docker', ['inspect', '--format', '{"state":{{json .State}},"restart_count":{{.RestartCount}}}', container], { timeout: 5000, maxBuffer: 4096 })).stdout);
    return { ...data.state, restart_count: data.restart_count };
  };
  const initial = await inspect();
  assert.ok(initial.Running && !initial.Paused, 'LiveKit server must be running and unpaused');
  reconnect.transport_scope = 'Server process and both browser/agent/Egress RTC transports pause; no restart';
  reconnect.server_before = { started_at: initial.StartedAt, restart_count: initial.restart_count };
  let containerPaused = false;
  try {
    await runFile('docker', ['pause', container], { timeout: 5000, maxBuffer: 4096 });
    containerPaused = true;
    assert.ok((await inspect()).Paused, 'LiveKit server pause was not applied');
    reconnect.container_pause_verified = true;
    const cutAt = Date.now();
    reconnect.signals_closed = await page.evaluate(() => {
      let count = 0;
      for (const socket of window.__anitaBrowserFixture.signalSockets) if (socket.readyState === WebSocket.OPEN) { socket.close(4000, 'fixture-network-cut'); count++; }
      return count;
    });
    assert.ok(reconnect.signals_closed > 0, 'no live RTC signal socket to interrupt');
    await checkpoint();
    while (Date.now() - cutAt < reconnect.requested_outage_ms) {
      await pause(1000);
      reconnect.samples.push({ phase: 'offline', ...await rtcSnapshot() });
      await checkpoint();
    }
    reconnect.actual_outage_ms = Date.now() - cutAt;
    assert.ok(reconnect.actual_outage_ms < 45000, 'outage exceeded participant absence budget');
    await runFile('docker', ['unpause', container], { timeout: 5000, maxBuffer: 4096 });
    containerPaused = false;
    assert.ok(!(await inspect()).Paused, 'LiveKit server stayed paused');
    reconnect.container_unpause_verified = true;
    const restoredAt = Date.now();
    let previous = reconnect.samples.at(-1);
    let mediaResumed = false;
    while (Date.now() - restoredAt < 30000) {
      await pause(1000);
      const sample = await rtcSnapshot();
      reconnect.samples.push({ phase: 'restored', ...sample });
      const openAgain = sample.signal_open_count > baseline.signal_open_count;
      if (hasReceivedMediaGrowth(previous, sample) && sample.peers.some(peer => peer.connection === 'connected')) {
        if (!mediaResumed) reconnect.media_recovered_after_restore_ms = Date.now() - restoredAt;
        mediaResumed = true;
        if (openAgain) { reconnect.recovered_after_restore_ms = Date.now() - restoredAt; break; }
      }
      previous = sample;
    }
    const last = reconnect.samples.at(-1);
    const lossSamples = reconnect.samples.filter(sample => sample.phase === 'offline');
    const disconnected = lossSamples.some(sample => sample.peers.some(peer => baselinePeerIds.has(peer.index) && (['disconnected', 'failed'].includes(peer.ice) || ['disconnected', 'failed'].includes(peer.connection))));
    const reliable = sample => sample.peers.some(peer => baselinePeerIds.has(peer.index) && peer.stats_ok);
    const stalled = lossSamples.some((sample, index) => index >= 2 && reliable(sample) && reliable(lossSamples[index - 2]) && !hasReceivedMediaGrowth(lossSamples[index - 2], sample));
    reconnect.rtc_disruption_observed = disconnected || stalled;
    reconnect.signal_reopened = last.signal_open_count > baseline.signal_open_count;
    reconnect.received_media_resumed = mediaResumed;
    reconnect.after_identity = await durableIdentity(callId);
    const finalServer = await inspect();
    reconnect.server_after = { started_at: finalServer.StartedAt, restart_count: finalServer.restart_count };
    reconnect.agent_server_after = await agentIdentity();
    reconnect.checks.agent_server_not_restarted = reconnect.agent_server_before.started_at === reconnect.agent_server_after.started_at;
    reconnect.checks.server_not_restarted = initial.StartedAt === finalServer.StartedAt && initial.restart_count === finalServer.restart_count;
    reconnect.checks.same_agent_owner_pid = reconnect.before_identity.agent_owner_pid === reconnect.after_identity.agent_owner_pid;
    reconnect.checks.same_active_egress = reconnect.before_identity.egress_id === reconnect.after_identity.egress_id && reconnect.before_identity.egress_status === '1' && reconnect.after_identity.egress_status === '1';
    reconnect.checks.real_rtc_reconnect = realReconnectObserved(reconnect);
    reconnect.checks.ui_reconnecting_observed = last.ui_reconnecting_seen;
    reconnect.checks.same_durable_identity = identityPreserved(reconnect.before_identity, reconnect.after_identity);
    reconnect.checks.no_end_or_new_call = endRequestCount === endRequestsBefore && createRequestCount === createsBefore;
    const current = await state(callId);
    reconnect.after_state = current;
    reconnect.checks.call_active_after_reconnect = (current.state || current.call_state) === 'active';
    await checkpoint();
    assert.ok(reconnect.checks.agent_server_not_restarted, 'AgentServer restarted during reconnect');
    assert.ok(reconnect.checks.server_not_restarted, 'server restarted during reconnect');
    assert.ok(reconnect.checks.same_agent_owner_pid, 'agent owner changed during reconnect');
    assert.ok(reconnect.checks.same_active_egress, 'Egress changed or became terminal during reconnect');
    assert.ok(reconnect.checks.real_rtc_reconnect, 'RTC interruption and recovery were not observed');
    assert.ok(reconnect.checks.ui_reconnecting_observed, 'UI did not show reconnecting');
    assert.ok(reconnect.checks.same_durable_identity, 'reconnect changed durable identity');
    assert.ok(reconnect.checks.no_end_or_new_call, 'reconnect triggered end or a new call');
    assert.ok(reconnect.checks.call_active_after_reconnect, 'call not active after reconnect');
    const screenshot = reportFile.replace('.json', `-call${result.index}-reconnected.png`);
    await page.screenshot({ path: screenshot, fullPage: true }); await chmod(screenshot, 0o600);
    reconnect.screenshot = path.relative(root, screenshot);
    Object.assign(result.checks, reconnect.checks);
  } finally {
    if (containerPaused || (await inspect()).Paused) {
      await runFile('docker', ['unpause', container], { timeout: 5000, maxBuffer: 4096 });
      reconnect.container_unpause_verified = !(await inspect()).Paused;
    }
  }
}

async function runCall(index) {
  const result = {
    index,
    started_at: new Date().toISOString(),
    checks: {},
    transitions: [],
  };
  report.calls.push(result);
  result.phase = "creating";
  const trackOffset = await page.evaluate(
    () => window.__anitaBrowserFixture.tracks.length,
  );
  const created = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/calls" &&
      response.request().method() === "POST",
    { timeout: 30000 },
  );
  await page
    .getByRole("button", { name: "Hablar con Anita", exact: true })
    .click();
  const response = await created;
  assert.equal(response.status(), 200, "create call failed");
  const initial = await response.json();
  assert.match(
    initial.call_id || "",
    /^[a-f0-9-]{36}$/i,
    "opaque call id required",
  );
  const callId = initial.call_id;
  callIds.add(callId);
  result.call_id = callId;
  await checkpoint();
  assert.ok(
    !report.calls.slice(0, -1).some((call) => call.call_id === callId),
    "new call reused an ID",
  );
  result.checks.new_call_id = true;
  result.phase = "waiting_transcripts";
  const started = Date.now();
  let lastTransition;
  let heardBoth = false;
  while (Date.now() - started < 90000) {
    const current = await state(callId);
    const key = [
      current.state || current.call_state,
      current.capture || current.capture_state,
      current.delivery || current.delivery_state,
    ].join("/");
    if (key !== lastTransition) {
      result.transitions.push({ elapsed_ms: Date.now() - started, ...current });
      lastTransition = key;
      await checkpoint();
    }
    assert.ok(
      !["failed", "abandoned"].includes(current.state || current.call_state),
      "call terminated before dialogue",
    );
    const counts = await page.locator(".transcript").evaluate((element) => ({
      user: element.querySelectorAll(".message.user").length,
      agent: element.querySelectorAll(".message:not(.user)").length,
      user_chars: Array.from(
        element.querySelectorAll(".message.user p"),
      ).reduce((sum, item) => sum + item.textContent.length, 0),
      agent_chars: Array.from(
        element.querySelectorAll(".message:not(.user) p"),
      ).reduce((sum, item) => sum + item.textContent.length, 0),
    }));
    if (
      (current.state || current.call_state) === "active" &&
      counts.user >= 1 &&
      counts.agent >= 1 &&
      counts.user_chars > 10 &&
      counts.agent_chars > 10
    ) {
      result.transcript_counts = counts;
      heardBoth = true;
      break;
    }
    await pause(1000);
  }
  assert.ok(heardBoth, "both transcript roles did not arrive");
  result.checks.native_transcript_both_roles = true;
  const device = await page.evaluate((offset) => {
    const value = window.__anitaBrowserFixture;
    return {
      audio: value.tracks
        .slice(offset)
        .filter((track) => track.kind === "audio").length,
      video: value.tracks
        .slice(offset)
        .filter((track) => track.kind === "video").length,
    };
  }, trackOffset);
  assert.ok(device.audio >= 1, "no fake microphone acquired");
  assert.equal(device.video, 0, "camera acquired unexpectedly");
  result.checks.fake_audio_no_camera = true;
  if (mode === "reconnect") await reconnectCall(result, callId);
  const screenshot = reportFile.replace(".json", `-call${index}-active.png`);
  await page.screenshot({ path: screenshot, fullPage: true });
  await chmod(screenshot, 0o600);
  result.screenshot = path.relative(root, screenshot);
  // Give the first response a little room; the test does not infer audio completeness from text.
  await pause(3000);
  result.phase = "hanging_up";
  endGate = true;
  const hungAt = Date.now();
  await page.getByRole("button", { name: "Colgar", exact: true }).click();
  await page.waitForFunction(
    (offset) => {
      const tracks = window.__anitaBrowserFixture.tracks.slice(offset);
      return (
        tracks.length && tracks.every((track) => track.readyState === "ended")
      );
    },
    trackOffset,
    { timeout: 2000, polling: 20 },
  );
  const ended = await page.evaluate((offset) => {
    const value = window.__anitaBrowserFixture;
    const last = value.stopped
      .filter((event) => event.at >= value.clickAt)
      .at(-1);
    return {
      count: value.tracks.slice(offset).length,
      all_ended: value.tracks
        .slice(offset)
        .every((track) => track.readyState === "ended"),
      stop_after_click_ms: last ? last.at - value.clickAt : null,
    };
  }, trackOffset);
  result.microphone = ended;
  await checkpoint();
  assert.ok(
    ended.all_ended &&
      ended.stop_after_click_ms !== null &&
      ended.stop_after_click_ms <= 2000,
    "microphone stop exceeded budget",
  );
  result.checks.microphone_stopped_within_2s = true;
  await page
    .getByText("Llamada terminada", { exact: true })
    .waitFor({ timeout: 3000 });
  result.checks.ended_ui_without_waiting_backend = true;
  result.phase = "waiting_audio";
  let terminal;
  let verified = false;
  const deliveryDeadline = Date.now() + 120000;
  while (Date.now() < deliveryDeadline) {
    const current = await state(callId);
    const lifecycle = current.state || current.call_state;
    const delivery = current.delivery || current.delivery_state;
    const key = [
      lifecycle,
      current.capture || current.capture_state,
      delivery,
    ].join("/");
    if (key !== lastTransition) {
      result.transitions.push({
        since_hangup_ms: Date.now() - hungAt,
        ...current,
      });
      lastTransition = key;
      await checkpoint();
    }
    if (!terminal && ["closed", "failed", "abandoned"].includes(lifecycle)) {
      terminal = current;
      result.close_ms = Date.now() - hungAt;
    }
    if (delivery === "verified") {
      verified = true;
      result.final = current;
      result.delivery_ms = Date.now() - hungAt;
      break;
    }
    if (["failed", "cancelled", "missing_trace"].includes(delivery)) {
      result.final = current;
      break;
    }
    await pause(1000);
  }
  result.checks.call_closed_within_30s = !!terminal && result.close_ms <= 30000;
  result.checks.audio_verified_within_120s = verified;
  assert.ok(
    result.checks.call_closed_within_30s,
    "call did not close within 30 seconds",
  );
  assert.ok(
    verified,
    "audio was not verified automatically within 120 seconds",
  );
  await page
    .getByText(/Audio:.*disponible en Langfuse/)
    .waitFor({ timeout: 10000 });
  result.checks.verified_ui = true;
  for (const field of ['conversation_id', 'trace_id', 'recording_id']) {
    assert.ok(result.final[field], 'final correlation ID missing');
    assert.ok(!report.calls.slice(0, -1).some(previous => previous.final?.[field] === result.final[field]), 'new call reused a correlation ID');
  }
  result.checks.new_correlation_ids = true;
  const finishedScreenshot = reportFile.replace(
    ".json",
    `-call${index}-finished.png`,
  );
  await page.screenshot({ path: finishedScreenshot, fullPage: true });
  await chmod(finishedScreenshot, 0o600);
  result.finished_screenshot = path.relative(root, finishedScreenshot);
  completed.add(callId);
  result.passed = Object.values(result.checks).every(Boolean);
  result.phase = "done";
  endGate = false;
  if (index < callCount) {
    await page
      .getByRole("button", { name: "Nueva llamada", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Hablar con Anita", exact: true })
      .waitFor();
  }
}
try {
  await mkdir(path.dirname(reportFile), { recursive: true, mode: 0o700 });
  const browserFixture = await paddedFixture();
  browser = await chromium.launch({
    executablePath: chrome,
    headless: true,
    args: [
      "--use-fake-device-for-media-stream",
      "--use-fake-ui-for-media-stream",
      `--use-file-for-fake-audio-capture=${browserFixture}`,
      "--mute-audio",
      "--autoplay-policy=no-user-gesture-required",
    ],
  });
  context = await browser.newContext({
    viewport: { width: 1100, height: 1000 },
    permissions: ["microphone"],
  });
  await instrument();
  page = await context.newPage();
  page.on("pageerror", () => {
    report.diagnostics.page_errors++;
  });
  page.on("console", (message) => {
    if (message.type() === "error") report.diagnostics.console_errors++;
  });
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.origin === base && request.method() === 'POST') {
      if (url.pathname === '/api/calls') createRequestCount++;
      if (/^\/api\/calls\/[^/]+\/end$/.test(url.pathname)) endRequestCount++;
    }
    if (
      ["http:", "https:", "ws:", "wss:"].includes(url.protocol) &&
      !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
    )
      report.diagnostics.external_requests++;
  });
  page.on("websocket", (socket) => {
    const url = new URL(socket.url());
    if (!["localhost", "127.0.0.1", "[::1]"].includes(url.hostname))
      report.diagnostics.external_requests++;
  });
  if (["abort-end", "delay-end"].includes(mode))
    await page.route("**/api/calls/*/end", async (route) => {
      if (!endGate) {
        await route.continue();
        return;
      }
      interceptCount++;
      if (mode === "abort-end") await route.abort("failed");
      else {
        await pause(6000);
        try {
          await route.continue();
        } catch {}
      }
    });
  report.phase = "authenticating";
  await page.goto(base, { waitUntil: "networkidle", timeout: 30000 });
  await page.getByLabel("Contraseña de acceso local").fill(password);
  const login = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/auth" &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  assert.equal((await login).status(), 200, "local login failed");
  const auth = await context.request.get(`${base}/api/auth`);
  csrf = (await auth.json()).csrf;
  assert.ok(csrf, "session csrf missing");
  report.checks.local_authentication = true;
  report.phase = "calling";
  for (let index = 1; index <= callCount; index++) await runCall(index);
  report.checks.no_external_requests =
    report.diagnostics.external_requests === 0;
  report.checks.no_page_errors = report.diagnostics.page_errors === 0;
  report.checks.end_request_fault_injected =
    ["normal", "reconnect"].includes(mode) || interceptCount >= callCount;
  report.intercepted_end_requests = interceptCount;
  report.passed =
    report.calls.every((call) => call.passed) &&
    Object.values(report.checks).every(Boolean);
} catch (error) {
  // Do not serialize Playwright errors, source snippets, request bodies or dialogue.
  report.failure = {
    type:
      error instanceof assert.AssertionError
        ? "assertion"
        : error.name || "Error",
    code: error.code || null,
    check: ["state API unavailable", "both transcript roles did not arrive", "call did not close within 30 seconds", "audio was not verified automatically within 120 seconds", "microphone stop exceeded budget", "RTC baseline did not receive media", "RTC interruption and recovery were not observed", "server restarted during reconnect", "AgentServer restarted during reconnect", "agent owner changed during reconnect", "Egress changed or became terminal during reconnect", "UI did not show reconnecting", "reconnect changed durable identity", "reconnect triggered end or a new call", "call not active after reconnect"].find(value => error.message?.startsWith(value)) || null,
  };
  report.passed = false;
  if (page && !page.isClosed()) {
    try {
      const failedScreenshot = reportFile.replace('.json', '-failure.png');
      await page.screenshot({ path: failedScreenshot, fullPage: true, timeout: 3000 });
      await chmod(failedScreenshot, 0o600);
      report.failure_screenshot = path.relative(root, failedScreenshot);
    } catch {}
  }
} finally {
  for (const callId of callIds)
    if (!completed.has(callId)) {
      try {
        await closeCall(callId);
      } catch {}
    }
  if (context) await context.close().catch(() => {});
  if (browser) await browser.close().catch(() => {});
  if (temporaryFixture)
    await rm(temporaryFixture, { recursive: true, force: true });
  report.finished_at = new Date().toISOString();
  await writeFile(reportFile, JSON.stringify(report, null, 2) + "\n", {
    mode: 0o600,
  });
  await chmod(reportFile, 0o600);
}
console.log(
  JSON.stringify({
    passed: report.passed,
    mode,
    calls: report.calls.map((call) => ({
      call_id: call.call_id,
      passed: !!call.passed,
      checks: call.checks,
      close_ms: call.close_ms,
      delivery_ms: call.delivery_ms,
    })),
    report: path.relative(root, reportFile),
    diagnostics: report.diagnostics,
  }),
);
process.exitCode = report.passed ? 0 : 1;
