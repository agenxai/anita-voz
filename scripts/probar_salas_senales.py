"""Real local Egress signal fixture, without agent dispatch or sound devices.

Run from the project: ``uv run python -m scripts.probar_salas_senales``.
Requires the existing local LiveKit/Egress/Seaweed stack and host ffmpeg. It
creates two STANDARD participants, routes by identity, republishes one track,
and reads only its own S3 object. Originals remain private for inspection.
"""
import argparse
import asyncio
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import time
from uuid import uuid4
import wave

from dotenv import load_dotenv
from livekit import api, rtc
from livekit.protocol import egress, models
import numpy as np

from anita.integrations.s3_archive import client
from anita.recordings.store import atomic_json, private_directory
from anita.rooms.config import RoomSettings
from anita.rooms.livekit import Transport


ROOT = Path(__file__).resolve().parents[1]
RATE = 48000
FRAME = 960
STEP = FRAME / RATE
DURATION = 19.0
AMPLITUDE = 10000
TERMINAL = {egress.EGRESS_COMPLETE, egress.EGRESS_FAILED,
            egress.EGRESS_ABORTED, egress.EGRESS_LIMIT_REACHED}
# The greeting is the first two seconds of the agent's 880 Hz segment.
SIGNALS = (
    ('agent_greeting_and_overlap', 1, 1.0, 5.0, 880),
    ('user_overlap', 0, 3.0, 5.0, 440),
    ('agent_interrupted', 1, 6.0, 7.2, 660),
    ('user_interrupting', 0, 7.2, 9.0, 550),
    ('user_before_republish', 0, 10.0, 11.5, 770),
    ('agent_through_republish', 1, 10.0, 15.5, 1320),
    ('user_after_republish', 0, 12.5, 15.5, 770),
    ('user_tail', 0, 16.0, 18.0, 990),
    ('agent_tail', 1, 16.0, 18.0, 1540),
)


def frequency(channel, second):
    for _, role, start, end, hz in SIGNALS:
        if role == channel and start <= second < end:
            return hz
    return 0


async def wait_status(transport, row, eid, wanted, seconds=40):
    async with asyncio.timeout(seconds):
        while True:
            info = next((item for item in await transport.egresses(row)
                         if item.egress_id == eid), None)
            if info and info.status in wanted:
                return info
            if info and info.status in TERMINAL:
                raise RuntimeError('egress_terminated_before_ready')
            await asyncio.sleep(.2)


async def publish(room, sources):
    source = rtc.AudioSource(RATE, 1, queue_size_ms=200)
    sources.append(source)
    track = rtc.LocalAudioTrack.create_audio_track('synthetic-microphone', source)
    publication = await room.local_participant.publish_track(
        track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE,
                                      dtx=False, red=True))
    return source, publication.sid


async def send_fixture(room, channel, source, sid, sources, origin, report):
    """Pace each 20 ms frame; publishing never uses the system microphone."""
    lateness = []
    for index in range(round(DURATION / STEP)):
        scheduled = origin + index * STEP
        await asyncio.sleep(max(0, scheduled - time.monotonic()))
        if channel == 0 and index == round(11.5 / STEP):
            await source.wait_for_playout()
            await room.local_participant.unpublish_track(sid)
            report['republish']['unpublished_at_seconds'] = time.monotonic() - origin
            source = None
        if channel == 0 and index == round(12.5 / STEP):
            source, new_sid = await publish(room, sources)
            report['republish'].update(new_track_sid=new_sid,
                                       published_at_seconds=time.monotonic() - origin,
                                       identity_after=room.local_participant.identity)
        lateness.append(max(0, time.monotonic() - scheduled))
        if source is None:
            continue
        hz = frequency(channel, index * STEP)
        samples = np.zeros(FRAME, dtype='<i2') if not hz else (
            AMPLITUDE * np.sin(2 * np.pi * hz * (index * FRAME + np.arange(FRAME)) / RATE)
        ).astype('<i2')
        await source.capture_frame(rtc.AudioFrame(samples.tobytes(), RATE, 1, FRAME))
    if source:
        await source.wait_for_playout()
    report.setdefault('sender', {})[str(channel)] = {
        'frames_scheduled': round(DURATION / STEP),
        'max_lateness_seconds': max(lateness),
        'p99_lateness_seconds': float(np.percentile(lateness, 99)),
    }


def download(settings, key, target, expected_size):
    s3 = client(settings.s3_endpoint, settings.s3_key, settings.s3_secret)
    response = s3.get_object(Bucket=settings.bucket, Key=key)
    digest = hashlib.sha256()
    size = 0
    try:
        with target.open('xb') as file:
            while block := response['Body'].read(65536):
                size += len(block)
                if size > 10 * 1024 * 1024:
                    raise ValueError('fixture_original_oversize')
                file.write(block)
                digest.update(block)
            file.flush()
            os.fsync(file.fileno())
    finally:
        response['Body'].close()
        s3.close()
    if size != expected_size or size != response['ContentLength']:
        raise ValueError('fixture_original_size_mismatch')
    return {'size': size, 'sha256': digest.hexdigest(), 'size_matches_terminal': True}


async def decode(original, target):
    process = await asyncio.create_subprocess_exec(
        'ffmpeg', '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe',
        '-i', str(original), '-map', '0:a:0', '-ar', '16000', '-ac', '2',
        '-c:a', 'pcm_s16le', '-fs', str(10 * 1024 * 1024), str(target),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    try:
        await asyncio.wait_for(process.wait(), 20)
        if process.returncode:
            raise ValueError('fixture_decode_failed')
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


def analyze(path):
    with wave.open(str(path), 'rb') as audio:
        rate, channels, width = audio.getframerate(), audio.getnchannels(), audio.getsampwidth()
        if (rate, channels, width) != (16000, 2, 2):
            raise ValueError('fixture_pcm_format')
        values = np.frombuffer(audio.readframes(audio.getnframes()), dtype='<i2').reshape(-1, 2)
    length = rate // 50
    blocks = values[:len(values) // length * length].reshape(-1, length, 2).astype(float)
    clock = (np.arange(len(blocks)) + .5) * STEP
    rms = np.sqrt(np.mean(blocks ** 2, axis=1))
    scores = {}
    for hz in {entry[4] for entry in SIGNALS}:
        carrier = np.exp(-2j * np.pi * hz * np.arange(length) / rate)
        scores[hz] = np.abs(np.einsum('nsc,s->nc', blocks, carrier)) * 2 / length
    greeting = np.flatnonzero(scores[880][:, 1] > 1500)
    if not len(greeting):
        raise ValueError('fixture_greeting_missing')
    offset = float(clock[greeting[0]] - 1.0)
    aligned = clock - offset
    checks = {}
    metrics = []
    for label, role, start, end, hz in SIGNALS:
        interior = (aligned >= start + .12) & (aligned <= end - .12)
        search = (aligned >= start - .3) & (aligned <= end + .3)
        present = scores[hz][:, role] > 1500
        hits = np.flatnonzero(search & present)
        if not len(hits) or not np.any(interior):
            metrics.append({'segment': label, 'passed': False})
            checks[label] = False
            continue
        onset, ended = float(aligned[hits[0]] - STEP/2), float(aligned[hits[-1]] + STEP/2)
        observed = float(np.sum(search & present) * STEP)
        coverage = float(np.mean(present[interior]))
        amplitude = float(np.median(scores[hz][interior, role]))
        leakage = float(np.median(scores[hz][interior, 1-role])) / max(amplitude, 1)
        passed = (coverage >= .97 and observed >= end-start-.14 and
                  abs(onset-start) <= .25 and abs(ended-end) <= .25 and leakage < .04)
        metrics.append({'segment': label, 'channel': role, 'frequency_hz': hz,
                        'expected_seconds': end-start, 'active_seconds': observed,
                        'interior_coverage': coverage, 'onset_seconds': onset,
                        'end_seconds': ended, 'median_amplitude': amplitude,
                        'other_channel_ratio': leakage, 'passed': bool(passed)})
        checks[label] = bool(passed)
    correlations = []
    for role in (0, 1):
        active = np.max(np.stack([scores[hz][:, role] for hz in
                                 {s[4] for s in SIGNALS if s[1] == role}]), axis=0) > 1500
        expected = np.zeros(len(clock), dtype=bool)
        for _, channel, start, end, _ in SIGNALS:
            if channel == role:
                expected |= (aligned >= start) & (aligned < end)
        fixture = (aligned >= 0) & (aligned < DURATION)
        value = float(np.corrcoef(expected[fixture], active[fixture])[0, 1])
        correlations.append({'channel': role, 'activity_envelope_correlation': value})
        checks['envelope_channel_' + str(role)] = bool(value >= .94)
    quiet = ((aligned >= .2) & (aligned < .8)) | ((aligned > 5.2) & (aligned < 5.8)) | \
            ((aligned > 9.2) & (aligned < 9.8)) | ((aligned > 18.2) & (aligned < 18.8))
    silence_rms = np.max(rms[quiet], axis=0).tolist()
    checks['both_silent_intervals'] = all(value < 250 for value in silence_rms)
    cut = (aligned > 7.4) & (aligned < 8.8)
    gap = (aligned > 11.7) & (aligned < 12.3)
    checks['agent_cut_is_silent'] = bool(np.max(rms[cut, 1]) < 250)
    checks['unpublished_user_gap_is_silent'] = bool(np.max(rms[gap, 0]) < 250)
    checks['other_channel_survives_republish_gap'] = bool(np.min(scores[1320][gap, 1]) > 1500)
    greeting_window = (aligned >= 1.02) & (aligned <= 2.98)
    checks['greeting_complete'] = bool(np.mean(scores[880][greeting_window, 1] > 1500) >= .97)
    return {'format': {'channels': channels, 'sample_rate': rate, 'frames': len(values),
                       'duration_seconds': len(values)/rate},
            'fixture_offset_seconds': offset, 'segments': metrics, 'correlations': correlations,
            'silence_max_rms_by_channel': silence_rms, 'checks': checks}


async def run(output):
    load_dotenv(ROOT/'.env.local')
    load_dotenv(ROOT/'.env.rooms.local', override=True)
    settings = RoomSettings.load()
    transport = Transport(settings)
    identifier = uuid4().hex
    row = {'call_id': str(uuid4()), 'room_name': 'signals-' + identifier,
           'participant_identity': 'user-' + identifier, 'agent_identity': 'voice-' + identifier,
           'object_key': 'signals/' + identifier + '/original.ogg'}
    directory = private_directory(ROOT/'livekit-infra'/'spike'/('signals-' + identifier))
    rooms, sources, tasks = [], [], []
    eid = None
    report = {'schema_version': 1, 'fixture': 'synthetic_tones_overlap_cut_republish_v1',
              'passed': False, 'room_name': row['room_name'], 'object_key': row['object_key'],
              'artifacts_directory': str(directory.relative_to(ROOT)), 'started_at': time.time(),
              'republish': {}, 'checks': {}, 'cleanup': {},
              'scope': 'Real RTC/Egress/S3 synthetic signals; no agent dispatch, inference, CRM or sound devices.'}
    error = None
    try:
        await transport.create(row)
        publications = []
        for identity in (row['participant_identity'], row['agent_identity']):
            room = rtc.Room()
            rooms.append(room)
            token = api.AccessToken(settings.key, settings.secret).with_identity(identity).with_kind('standard') \
                .with_ttl(timedelta(minutes=5)).with_grants(api.VideoGrants(
                    room_join=True, room=row['room_name'], can_publish=True,
                    can_publish_sources=['microphone'], can_subscribe=False, can_publish_data=False)).to_jwt()
            await room.connect(settings.url, token, rtc.RoomOptions(auto_subscribe=False))
            publications.append(await publish(room, sources))
        participants = await transport.participants(row)
        own = [item for item in participants if item.identity in
               (row['participant_identity'], row['agent_identity'])]
        report['checks']['two_standard_participants'] = len(own) == 2 and all(
            item.kind == models.ParticipantInfo.STANDARD for item in own)
        report['participant_kinds'] = [models.ParticipantInfo.Kind.Name(item.kind) for item in own]
        started = time.monotonic()
        info = await transport.start(row)
        eid = info.egress_id
        report['egress_id'] = eid
        info = await wait_status(transport, row, eid, {egress.EGRESS_ACTIVE})
        report['readiness_seconds'] = time.monotonic() - started
        report['checks']['route_identity_matches'] = transport.matches(info, row)
        report['checks']['ready_before_first_frame'] = True
        report['republish'].update(old_track_sid=publications[0][1],
                                   identity_before=rooms[0].local_participant.identity)
        origin = time.monotonic() + .25
        tasks = [asyncio.create_task(send_fixture(room, channel, source, sid, sources, origin, report))
                 for channel, (room, (source, sid)) in enumerate(zip(rooms, publications))]
        async with asyncio.timeout(DURATION + 15):
            await asyncio.gather(*tasks)
        # Hold both participant identities while Egress finalizes its own expected file.
        await asyncio.sleep(.5)
        stopped = time.monotonic()
        await transport.stop(eid)
        info = await wait_status(transport, row, eid, TERMINAL)
        report['terminal_seconds'] = time.monotonic() - stopped
        report['terminal_status'] = egress.EgressStatus.Name(info.status)
        report['checks']['terminal_complete'] = info.status == egress.EGRESS_COMPLETE
        files = [item for item in info.file_results if item.filename == row['object_key'] or
                 item.filename.endswith('/' + row['object_key'])]
        if len(files) != 1:
            raise ValueError('fixture_expected_file_missing')
        original, pcm = directory/'original.ogg', directory/'audio.wav'
        report['original'] = await asyncio.to_thread(download, settings, row['object_key'], original, files[0].size)
        await decode(original, pcm)
        report['audio'] = analyze(pcm)
        report['checks'].update(report['audio']['checks'])
        report['checks']['new_track_same_identity'] = (
            report['republish']['old_track_sid'] != report['republish']['new_track_sid'] and
            report['republish']['identity_before'] == report['republish']['identity_after'])
    except Exception as caught:
        error = caught
        report['error_type'] = type(caught).__name__
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for index, room in enumerate(rooms):
            try:
                await asyncio.wait_for(room.disconnect(), 10)
                report['cleanup']['rtc_' + str(index) + '_disconnected'] = True
            except Exception:
                report['cleanup']['rtc_' + str(index) + '_disconnected'] = False
        for source in sources:
            await source.aclose()
        report['cleanup']['sources_closed'] = len(sources)
        if eid:
            try:
                info = next((item for item in await transport.egresses(row) if item.egress_id == eid), None)
                if info and info.status not in TERMINAL:
                    await transport.stop(eid)
                    await wait_status(transport, row, eid, TERMINAL)
                report['cleanup']['egress_terminal'] = True
            except Exception:
                report['cleanup']['egress_terminal'] = False
        try:
            await transport.delete(row)
            report['cleanup']['room_absent'] = not bool(await transport.rooms(row['room_name']))
        except Exception:
            report['cleanup']['room_absent'] = False
        await transport.close()
        report['checks']['resources_closed'] = all(
            value is True for key, value in report['cleanup'].items() if key != 'sources_closed')
        report['finished_at'] = time.time()
        report['passed'] = error is None and bool(report['checks']) and all(report['checks'].values())
        output.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(output, report)
        atomic_json(directory/'result.json', report)
    print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                      'failed_checks': [name for name, passed in report['checks'].items() if not passed],
                      'error_type': report.get('error_type'), 'evidence': str(output),
                      'cleanup': report['cleanup']}))
    if not report['passed']:
        raise SystemExit(1)
    return report


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        default=ROOT/'verificaciones'/'salas-senales-republicacion.json')
    args = parser.parse_args()
    asyncio.run(run(args.output.absolute()))


if __name__ == '__main__':
    main()
