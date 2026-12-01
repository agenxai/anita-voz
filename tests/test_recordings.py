"""Controlled PCM fixtures, process/resource failures and durable delivery boundaries."""
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from uuid import uuid4
import wave

import numpy as np
from livekit import rtc
from livekit.agents.voice import io
from anita.recordings.capture import RecordingCapture,RecordingInput,RecordingOutput
from anita.recordings.encoder import inspect_wav
from anita.recordings.store import Store,Busy,atomic_json
from anita.recordings.processor import Processor
from anita.integrations.langfuse_media import MediaError,recording_payload,token,LangfuseMedia
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest


def frame(value=6000,seconds=.02,rate=16000):
    pcm=np.full(round(rate*seconds),value,dtype='<i2')
    return rtc.AudioFrame(pcm.tobytes(),rate,1,len(pcm))


class Sink(io.AudioOutput):
    def __init__(self):
        super().__init__(label='fixture',capabilities=io.AudioOutputCapabilities(pause=True),sample_rate=16000)
        self.frames=[]
    async def capture_frame(self,value):
        await super().capture_frame(value);self.frames.append(value)
    def flush(self): super().flush()
    def clear_buffer(self): self.on_playback_finished(playback_position=.1,interrupted=True)


class RecordingsCaptureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();os.chmod(self.temp.name,0o700)
        self.root=Path(self.temp.name).resolve()/'private'
        self.captures=[]
    async def asyncTearDown(self):
        for capture in self.captures:
            if not capture.closed: await capture.close(normal=False)
        self.temp.cleanup()
    def capture(self,**kwargs):
        capture=RecordingCapture(self.root,str(uuid4()),uuid4().hex,uuid4().hex[:16],min_free=0,**kwargs)
        self.captures.append(capture)
        return capture
    async def test_both_channels_timeline_and_interrupt_only_played_audio(self):
        capture=self.capture()
        output=RecordingOutput(Sink(),capture)
        capture.output=output
        for i in range(10):
            capture.push(0,capture.t0+i*.02,frame())
            await output.capture_frame(frame(-9000))
        output.on_playback_started(created_at=capture.t0+.2)
        output.clear_buffer()
        result=await capture.close()
        self.assertEqual(result.capture,'finalized')
        self.assertEqual(result.interruptions,1)
        with wave.open(str(capture.store.path(result.recording_id,'audio.wav')),'rb') as audio:
            pcm=np.frombuffer(audio.readframes(audio.getnframes()),dtype='<i2').reshape(-1,2)
        self.assertAlmostEqual(len(pcm)/16000,.3,delta=.005)
        self.assertTrue(np.all(pcm[:3200,0]==6000))
        self.assertTrue(np.all(pcm[:3200,1]==0))
        self.assertTrue(np.all(pcm[3200:4800,1]==-9000))
        self.assertFalse(capture.encoder.process.is_alive())
    async def test_progress_before_finish_does_not_duplicate_or_keep_unplayed_tail(self):
        capture=self.capture();output=RecordingOutput(Sink(),capture);capture.output=output
        for _ in range(10): await output.capture_frame(frame(-4000))
        output.on_playback_progressed(started_at=capture.t0,offset=0,duration=.06)
        output.on_playback_progressed(started_at=capture.t0+.06,offset=.06,duration=.04)
        output.on_playback_finished(playback_position=.1,interrupted=True)
        result=await capture.close()
        self.assertAlmostEqual(result.duration,.1,delta=.001)
    async def test_output_pending_limit_visible_and_call_still_consumes(self):
        capture=self.capture();sink=Sink();output=RecordingOutput(sink,capture,pending_bytes=100)
        for _ in range(2): await output.capture_frame(frame())
        result=await capture.close()
        self.assertEqual(result.cause,'output_pending_limit')
        self.assertEqual(len(sink.frames),2)
        self.assertLessEqual(output.bytes,100)
    async def test_unconfirmed_playback_is_partial(self):
        capture=self.capture();output=RecordingOutput(Sink(),capture);capture.output=output
        capture.push(0,capture.t0,frame())
        await output.capture_frame(frame())
        result=await capture.close()
        self.assertEqual(result.capture,'partial');self.assertEqual(result.cause,'playback_unconfirmed')
    async def test_duration_and_size_limits_never_finalized(self):
        for options,cause in [({'max_duration':.01},'duration_limit'),({'max_bytes':65536},'size_limit')]:
            capture=self.capture(**options)
            capture.push(0,capture.t0+2,frame())
            result=await capture.close()
            self.assertEqual(result.cause,cause);self.assertNotEqual(result.capture,'finalized')
    async def test_queue_saturation_and_deadline_kills_encoder_without_lingering_process(self):
        capture=self.capture(encoder_delay=.5)
        for i in range(10000): capture.push(0,capture.t0,frame())
        self.assertEqual(capture.manifest.cause,'queue_overflow')
        started=time.monotonic()
        result=await capture.close(timeout=.1)
        self.assertLess(time.monotonic()-started,1.5)
        self.assertFalse(capture.encoder.process.is_alive())
        self.assertNotEqual(result.capture,'finalized')
    async def test_one_session_capture_at_a_time_and_private_creation(self):
        capture=self.capture()
        with self.assertRaises(Busy): self.capture()
        manifest=capture.store.path(capture.manifest.recording_id,'manifest.json')
        self.assertEqual(manifest.stat().st_mode&0o777,0o600)
        self.assertEqual(manifest.parent.stat().st_mode&0o777,0o700)
        await capture.close()
    async def test_tombstone_survives_manifest_restore_and_stops_work(self):
        capture=self.capture();old=asdict(capture.manifest)
        capture.store.tombstone(capture.manifest.recording_id)
        capture.store.save(capture.manifest)
        result=await capture.close()
        atomic_json(capture.store.path(result.recording_id,'manifest.json'),old)
        self.assertTrue(capture.store.tombstoned(result.recording_id))
    async def test_orphan_truncation_repairs_header_without_claiming_complete(self):
        capture=self.capture()
        capture.push(0,capture.t0,frame())
        result=await capture.close()
        path=capture.store.path(result.recording_id,'audio.wav')
        with path.open('r+b') as file:
            file.seek(4);file.write(b'\x00'*4)
            file.seek(40);file.write(b'\x00'*4)
            file.seek(0,2);file.write(b'\x00')
        repaired=inspect_wav(path,repair=True)
        self.assertAlmostEqual(repaired['duration'],.02,delta=.001)
    async def test_symlink_and_manifest_path_injection_rejected(self):
        capture=self.capture();result=await capture.close()
        directory=capture.store.directory(result.recording_id)
        file=capture.store.path(result.recording_id,'audio.wav');file.unlink()
        file.symlink_to('/etc/passwd')
        with self.assertRaises(ValueError): capture.store.path(result.recording_id,'audio.wav')
        data=asdict(result);data['path']='../../etc/passwd'
        atomic_json(directory/'manifest.json',data)
        with self.assertRaises(ValueError): capture.store.load(result.recording_id)
    async def test_spool_full_blocks_new_capture_without_deleting_old(self):
        capture=self.capture();await capture.close()
        with self.assertRaises(ValueError): self.capture(max_spool=1)
        self.assertTrue(capture.store.path(capture.manifest.recording_id,'manifest.json').exists())


class FakeRepository:
    def __init__(self,manifest):
        self.row={'metadata':{'recording':manifest.identity,'observability':{'trace_id':manifest.trace_id}},'lifecycle':'closed'}
    async def get(self,cid): return self.row

class FakeMedia:
    def __init__(self,fail=None): self.fail=fail;self.calls=[]
    async def step(self,name):
        self.calls.append(name)
        if self.fail==name: raise MediaError('fixture_failure')
    async def trace(self,m): await self.step('trace')
    async def upload_url(self,m):
        await self.step('url');return {'mediaId':'fixture','uploadUrl':'signed'}
    async def put(self,*args): await self.step('put')
    async def confirm(self,m): await self.step('confirm')
    async def verify_media(self,m): await self.step('verify_media')
    async def publish(self,m): await self.step('publish')
    async def verify_observation(self,m): await self.step('verify_observation')


class RecordingsDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();os.chmod(self.temp.name,0o700)
        capture=RecordingCapture(Path(self.temp.name).resolve()/'private',str(uuid4()),uuid4().hex,uuid4().hex[:16],min_free=0)
        capture.push(0,capture.t0,frame())
        self.m=await capture.close();self.store=capture.store
        self.repository=FakeRepository(self.m)
    async def asyncTearDown(self): self.temp.cleanup()
    async def test_verified_requires_hash_and_observation_not_just_2xx(self):
        media=FakeMedia(fail='verify_media');processor=Processor(self.store,self.repository,media)
        result=await processor.process(self.m.recording_id)
        self.assertEqual(result.delivery,'pending');self.assertNotIn('publish',media.calls)
        media.fail=None
        result=await processor.process(self.m.recording_id,retry=True)
        self.assertEqual(result.delivery,'verified')
    async def test_manifest_identity_tamper_cannot_target_another_trace(self):
        m=self.store.load(self.m.recording_id);m.trace_id=uuid4().hex;self.store.save(m)
        media=FakeMedia();result=await Processor(self.store,self.repository,media).process(m.recording_id)
        self.assertEqual(result.delivery_error,'history_identity_mismatch');self.assertFalse(media.calls)
    async def test_tombstone_blocks_even_restored_pending_manifest(self):
        self.store.tombstone(self.m.recording_id)
        media=FakeMedia();result=await Processor(self.store,self.repository,media).process(self.m.recording_id,retry=True)
        self.assertEqual(result.delivery,'cancelled');self.assertFalse(media.calls)
    async def test_publication_failure_retains_same_observation_identity(self):
        media=FakeMedia(fail='verify_observation');processor=Processor(self.store,self.repository,media)
        result=await processor.process(self.m.recording_id)
        identity=result.identity
        self.assertEqual(result.delivery,'pending')
        media.fail=None;result=await processor.process(self.m.recording_id,retry=True)
        self.assertEqual(result.identity,identity);self.assertEqual(result.delivery,'verified')
    async def test_total_deadline_does_not_leave_async_task(self):
        media=FakeMedia()
        async def stalled(*args): await asyncio.sleep(60)
        media.put=stalled
        result=await Processor(self.store,self.repository,media,deadline=.05).process(self.m.recording_id)
        self.assertEqual(result.delivery_error,'attempt_timeout');self.assertEqual(result.lease_until,0)
    async def test_missing_trace_never_publishes_or_uploads(self):
        media=FakeMedia()
        async def missing(*args): raise MediaError('missing_trace')
        media.trace=missing
        result=await Processor(self.store,self.repository,media).process(self.m.recording_id)
        self.assertEqual(result.delivery,'missing_trace');self.assertFalse(media.calls)
    async def test_two_processors_cannot_take_same_task(self):
        with self.store.lock(self.m.recording_id):
            result=await Processor(self.store,self.repository,FakeMedia()).process(self.m.recording_id)
        self.assertIsNone(result)
    async def test_typed_otlp_has_only_token_and_technical_metadata(self):
        self.m.media_id='fixture'
        request=ExportTraceServiceRequest.FromString(recording_payload(self.m))
        span=request.resource_spans[0].scope_spans[0].spans[0]
        self.assertEqual(span.name,'anita.recording')
        attrs={a.key:a.value.string_value for a in span.attributes}
        self.assertEqual(attrs['langfuse.observation.type'],'span')
        self.assertIn(token('fixture'),attrs['langfuse.observation.output'])
        self.assertNotIn('audio.wav',str(request));self.assertNotIn('GENERATION',str(request))
        self.assertFalse(any('usage' in key for key in attrs))
    async def test_media_origin_never_sends_audio_to_arbitrary_url(self):
        media=LangfuseMedia('http://localhost:3001','key','secret',media_origin='http://localhost:18333')
        for url in ('http://example.com/audio','http://localhost:18333@evil.com/x','file:///etc/passwd'):
            with self.assertRaises(MediaError): media.validate_url(url)

class PublicInputTests(unittest.IsolatedAsyncioTestCase):
    async def test_burst_and_jitter_do_not_overwrite_sample_clock_and_detach_resets(self):
        class Input(io.AudioInput):
            def __init__(self): super().__init__(label='fixture');self.attached=0;self.detached=0
            async def __anext__(self): return frame()
            def on_attached(self): self.attached+=1
            def on_detached(self): self.detached+=1
        class Recording:
            def __init__(self): self.samples=[]
            def push(self,channel,stamp,value): self.samples.append((stamp,value.duration))
        recording=Recording();source=Input();wrapped=RecordingInput(source,recording)
        wrapped.on_attached()
        for _ in range(10): await wrapped.__anext__()
        stamps=[stamp for stamp,_ in recording.samples]
        self.assertAlmostEqual(stamps[-1]-stamps[0],.18,delta=.0001)
        wrapped.on_detached();wrapped.on_attached()
        await wrapped.__anext__()
        self.assertEqual(source.attached,2);self.assertEqual(source.detached,1)
        self.assertGreaterEqual(recording.samples[-1][0],stamps[-1]+.019)


class HTTPBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_json_is_read_to_eof_without_truncation(self):
        from aiohttp import web
        async def handler(request):
            response=web.StreamResponse();await response.prepare(request)
            for data in (b'{"media',b'Id":',b'"fixture"}'):
                await response.write(data);await asyncio.sleep(.01)
            await response.write_eof();return response
        app=web.Application();app.router.add_get('/api/public/media',handler)
        runner=web.AppRunner(app);await runner.setup()
        site=web.TCPSite(runner,'127.0.0.1',0);await site.start()
        port=site._server.sockets[0].getsockname()[1]
        try:
            async with LangfuseMedia(f'http://127.0.0.1:{port}','key','secret') as media:
                result=await media.request('GET','media')
                self.assertEqual(result,{'mediaId':'fixture'})
        finally: await runner.cleanup()


class S3MigrationPolicyTests(unittest.TestCase):
    def test_suspended_versioning_does_not_silently_drop_old_versions(self):
        from anita.integrations.s3_archive import inventory
        class Versioned:
            def get_bucket_versioning(self,**kwargs): return {'Status':'Suspended'}
        with self.assertRaisesRegex(ValueError,'versioned_bucket'):
            inventory(Versioned(),'fixture')

class AssemblyRecordingGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_adapter_attached_before_greeting_with_input_disabled(self):
        from types import SimpleNamespace
        from unittest.mock import patch,AsyncMock
        from anita.assistant import entrypoint,_recordings
        class Context: room=SimpleNamespace()
        ctx=Context();events=[]
        class Input:
            def set_audio_enabled(self,value): events.append(('gate',value))
        class Session:
            input=Input()
            async def start(self,**kwargs): events.append(('start',kwargs['record']))
            async def generate_reply(self,**kwargs): events.append(('greeting',None))
            async def aclose(self): events.append(('closed',None))
        class Capture:
            def attach(self,session,on_limit): events.append(('attach',None))
        _recordings[ctx]=Capture()
        try:
            with patch('anita.assistant.create_session',return_value=Session()),patch('anita.assistant.prepare_history',new=AsyncMock()):
                await entrypoint(ctx)
            self.assertEqual(events,[('gate',False),('start',False),('attach',None),('greeting',None),('gate',True)])
        finally: _recordings.pop(ctx,None)

class MaintenanceBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_image_or_schema_aborts_before_mutation(self):
        from anita.integrations.langfuse_maintenance import DockerMediaCatalog,WEB_IMAGE
        from unittest.mock import AsyncMock
        catalog=DockerMediaCatalog('fixture-postgres-1','anita-dev')
        catalog.command=AsyncMock(return_value='unknown-image')
        catalog.query=AsyncMock()
        with self.assertRaisesRegex(MediaError,'maintenance_version_unsupported'): await catalog.preflight()
        catalog.query.assert_not_awaited()
        catalog.command=AsyncMock(return_value=WEB_IMAGE)
        catalog.query=AsyncMock(return_value={'observation_media':['id']})
        with self.assertRaisesRegex(MediaError,'maintenance_schema_unsupported'): await catalog.preflight()
    async def test_ambiguous_association_or_wrong_field_never_deleted(self):
        from anita.integrations.langfuse_maintenance import DockerMediaCatalog
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory).resolve()/'private')
            manifest=store.create(str(uuid4()),uuid4().hex,uuid4().hex[:16],source='synthetic')
            manifest.media_id='fixture';manifest.sha256='a'*64
            catalog=DockerMediaCatalog('fixture-postgres-1','anita-dev')
            catalog.references=AsyncMock(return_value={'own':[{'field':'input'}]})
            catalog.query=AsyncMock()
            with self.assertRaisesRegex(MediaError,'catalog_identity_mismatch'):
                await catalog.unlink_own(manifest,store.path(manifest.recording_id,'association-backup.json'))
            catalog.query.assert_not_awaited()
            catalog.references=AsyncMock(return_value={'own':[]})
            with self.assertRaisesRegex(MediaError,'catalog_own_association_missing'):
                await catalog.unlink_own(manifest,store.path(manifest.recording_id,'association-backup.json'))

class StartupFailureTests(unittest.TestCase):
    def test_second_manifest_save_failure_reaps_started_encoder(self):
        from unittest.mock import patch
        import multiprocessing
        before={p.pid for p in multiprocessing.active_children()}
        original=Store.save;calls=0
        def failing_save(store,manifest):
            nonlocal calls
            calls+=1
            if calls==2: raise OSError('synthetic ENOSPC')
            return original(store,manifest)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()/'private'
            with patch.object(Store,'save',failing_save):
                with self.assertRaises(OSError):
                    RecordingCapture(root,str(uuid4()),uuid4().hex,uuid4().hex[:16],min_free=0)
            self.assertEqual({p.pid for p in multiprocessing.active_children()},before)
            manifests=list(Store(root).list())
            self.assertEqual(len(manifests),1);self.assertEqual(manifests[0].capture,'recording')
            with Store(root).lock(): pass
    def test_spawn_failure_closes_both_socket_ends(self):
        from unittest.mock import patch,MagicMock
        from anita.recordings.encoder import Encoder
        first,second=MagicMock(),MagicMock()
        process=MagicMock();process.start.side_effect=OSError('spawn fixture');process.pid=None
        context=MagicMock();context.Process.return_value=process
        with patch('anita.recordings.encoder.socket.socketpair',return_value=(first,second)),patch('anita.recordings.encoder.multiprocessing.get_context',return_value=context):
            with self.assertRaises(OSError): Encoder('unused',0,max_bytes=1000,max_duration=1)
        first.close.assert_called_once();second.close.assert_called_once()

class DeliveryCancellationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=RecordingsDeliveryTests.asyncSetUp
    asyncTearDown=RecordingsDeliveryTests.asyncTearDown
    async def test_cancelled_delivery_does_not_relabel_finalized_capture(self):
        media=FakeMedia();started=asyncio.Event()
        async def blocked(*args):
            started.set();await asyncio.sleep(60)
        media.put=blocked
        processor=Processor(self.store,self.repository,media)
        task=asyncio.create_task(processor.process(self.m.recording_id))
        await started.wait();task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        result=self.store.load(self.m.recording_id)
        self.assertEqual(result.capture,'finalized');self.assertEqual(result.cause,'none')
        self.assertEqual(result.delivery_error,'attempt_cancelled');self.assertEqual(result.lease_until,0)

class SDKFrameFragmentationTests(unittest.IsolatedAsyncioTestCase):
    async def test_large_sdk_frames_all_rates_channels_preserve_signal(self):
        for rate,channels in ((24000,1),(48000,1),(48000,2)):
            with self.subTest(rate=rate,channels=channels),tempfile.TemporaryDirectory() as directory:
                capture=RecordingCapture(Path(directory).resolve()/'private',str(uuid4()),uuid4().hex,uuid4().hex[:16],min_free=0)
                # 3 seconds in one valid SDK frame, far larger than a datagram.
                data=np.full((rate*3,channels),7000,dtype='<i2')
                value=rtc.AudioFrame(data.tobytes(),rate,channels,rate*3)
                self.assertEqual(value.data.nbytes,rate*3*channels*2)
                capture.push(0,capture.t0,value)
                capture.push(1,capture.t0,value)
                result=await capture.close()
                self.assertEqual(result.cause,'none');self.assertEqual(result.capture,'finalized')
                with wave.open(str(capture.store.path(result.recording_id,'audio.wav')),'rb') as audio:
                    pcm=np.frombuffer(audio.readframes(audio.getnframes()),dtype='<i2').reshape(-1,2)
                self.assertAlmostEqual(len(pcm)/16000,3,delta=.005)
                self.assertTrue(np.all(pcm==7000))

class PipeWorkerStartupFailureTests(unittest.IsolatedAsyncioTestCase):
    async def check_startup_cleanup(self,module,operation,error_code):
        from types import SimpleNamespace
        from unittest.mock import patch,MagicMock
        for failure in ('constructor','spawn','partial_spawn'):
            with self.subTest(failure=failure):
                read,write=MagicMock(),MagicMock()
                context=MagicMock();context.Pipe.return_value=(read,write)
                process=MagicMock();process.pid=12345 if failure=='partial_spawn' else None
                context.Process.return_value=process
                error=OSError('private/path signed_url=secret-do-not-report')
                if failure=='constructor': context.Process.side_effect=error
                else: process.start.side_effect=error
                with patch(module+'.multiprocessing.get_context',return_value=context):
                    with self.assertRaisesRegex(ValueError,'^'+error_code+'$'):
                        await operation(SimpleNamespace(size=1,mime='audio/wav',sha256='a'*64))
                read.close.assert_called_once();write.close.assert_called_once()
                if failure=='partial_spawn':
                    process.kill.assert_called_once()
                    process.join.assert_called_once_with(timeout=1)
                else:
                    process.kill.assert_not_called();process.join.assert_not_called()
                if failure!='constructor': process.close.assert_called_once()

    async def test_file_task_start_failure_closes_pipes_and_reaps_partial_child(self):
        from anita.recordings.worker import file_task
        await self.check_startup_cleanup('anita.recordings.worker',
            lambda manifest:file_task('save','private',manifest),'file_operation_start_failed')

    async def test_upload_start_failure_closes_pipes_and_reaps_partial_child(self):
        from anita.recordings.transfer import put_file
        await self.check_startup_cleanup('anita.recordings.transfer',
            lambda manifest:put_file('http://localhost/private?signature=secret','private',manifest,1),'upload_start_failed')
