"""Adversarial room recovery tests; fakes never contact LiveKit, S3 or inference.

Database cases require HISTORY_TEST_DATABASE_URL pointing at the isolated test DB.
Each case owns and removes only its generated UUIDs.
"""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import signal
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4
import wave

from livekit.protocol import egress

from anita.integrations.langfuse_media import MediaError
from anita.recordings.store import RoomManifest, Store, private_directory
from anita.rooms.config import RoomSettings
from anita.rooms.repository import Control
from anita.rooms.service import RoomService
from anita.rooms.worker import Publisher
from anita.rooms import media as room_media, worker, purge
from anita.rooms import session as room_session


def room_manifest(store, call_id=None):
    rid, cid, call = str(uuid4()), str(uuid4()), call_id or str(uuid4())
    private_directory(store.directory(rid))
    manifest = RoomManifest(
        rid, cid, '1' * 32, '2' * 16, '3' * 16,
        call_id=call, room_name='anita-' + uuid4().hex,
        user_identity='operator-test', agent_identity='agent-test',
        object_key=f'rooms/{call}/{rid}/original.ogg', egress_id='EG_test',
    )
    store.save(manifest)
    return manifest


def fake_transport(row, infos=()):
    transport = SimpleNamespace(
        rooms=AsyncMock(return_value=[SimpleNamespace(name=row.get('room_name','fixture'),
            sid=row.get('room_sid','RM_fixture'),metadata=json.dumps({'call_id':str(row.get('call_id','fixture'))}))]), create=AsyncMock(),
        dispatches=AsyncMock(return_value=[]), dispatch=AsyncMock(),
        participants=AsyncMock(return_value=[
            SimpleNamespace(identity=row['participant_identity']),
            SimpleNamespace(identity=row['agent_identity']),
        ]), egresses=AsyncMock(return_value=list(infos)),
        start=AsyncMock(), stop=AsyncMock(), delete=AsyncMock(), close=AsyncMock(),
        matches=Mock(return_value=True),
    )
    return transport


def egress_info(row, eid='EG_test', status=egress.EGRESS_ACTIVE):
    return SimpleNamespace(egress_id=eid, room_name=row['room_name'],
                           status=status, ended_at=123, file_results=[])


@unittest.skipUnless(os.getenv('HISTORY_TEST_DATABASE_URL'), 'requires isolated PostgreSQL')
class RoomEffectFailures(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.control = Control(os.environ['HISTORY_TEST_DATABASE_URL'])
        await self.control.open()
        await self.control.initialize()
        self.ids = []
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name).resolve())

    async def asyncTearDown(self):
        async with self.control.pool.connection() as conn:
            for cid in self.ids:
                for table in ('livekit_events', 'recording_jobs', 'web_calls'):
                    await conn.execute(f'DELETE FROM anita_rooms.{table} WHERE call_id=%s', (cid,))
        await self.control.close()
        self.temp.cleanup()

    async def prepared(self):
        row = await self.control.create(uuid4().hex, str(uuid4()))
        cid = str(row['call_id'])
        self.ids.append(cid)
        await self.control.reserve(cid, 100*1024**3)
        claim = await self.control.claim(cid, uuid4().hex, row['room_name'])
        manifest = room_manifest(self.store, cid)
        await self.control.bind(cid, claim['claim_token'], manifest, 'agent-test')
        await self.control.patch(cid, room_sid='RM_' + uuid4().hex,
                                 dispatch_id='AD_' + uuid4().hex)
        return await self.control.get(cid), manifest

    async def test_rejected_duplicate_and_wrong_room_cannot_end_claimed_call(self):
        from anita import assistant
        row,_=await self.prepared();cid=str(row['call_id'])
        proxy=SimpleNamespace(open=AsyncMock(),initialize=AsyncMock(),close=AsyncMock(),
            claim=self.control.claim,end=AsyncMock(wraps=self.control.end))
        with patch.object(room_session.RoomSettings,'load',return_value=SimpleNamespace(database_url='fixture')), \
             patch.object(room_session,'Control',return_value=proxy), \
             patch.object(assistant,'create_session') as create_session, \
             patch.object(assistant,'prepare_history',new_callable=AsyncMock) as prepare_history, \
             patch.object(assistant,'on_session_end',new_callable=AsyncMock) as finalize, \
             patch.object(assistant,'Anita') as agent:
            for name in (row['room_name'],'wrong-room-'+uuid4().hex):
                ctx=SimpleNamespace(job=SimpleNamespace(metadata=json.dumps({'call_id':cid}),id='duplicate-'+uuid4().hex),
                    room=SimpleNamespace(name=name),connect=AsyncMock())
                with self.assertRaisesRegex(RuntimeError,'room_job_claim_rejected'):
                    await room_session.room_entrypoint(ctx)
                ctx.connect.assert_not_awaited()
            create_session.assert_not_called();prepare_history.assert_not_awaited()
            finalize.assert_not_awaited();agent.assert_not_called();proxy.end.assert_not_awaited()
        current=await self.control.get(cid)
        self.assertEqual(current['state'],'preparing');self.assertEqual(current['job_id'],row['job_id'])

    async def test_early_hangup_without_start_finalizes_manifest_and_releases_reservation(self):
        row,manifest=await self.prepared();cid=str(row['call_id'])
        await self.control.reserve(cid,100*1024**3,5*100*1024**2)
        await self.control.end(cid)
        transport=fake_transport(row)
        await RoomService(self.control,transport).reconcile(cid)
        current=await self.control.get(cid)
        self.assertEqual((current['state'],current['capture']),('closed','missing'))
        self.assertIsNone(current['terminal_status']);self.assertFalse(current['start_intent'])
        before=await self.control.create(uuid4().hex,str(uuid4()));other=str(before['call_id']);self.ids.append(other)
        async with self.control.pool.connection() as conn:
            used=(await(await conn.execute("SELECT coalesce(sum(reservation_bytes),0) AS bytes FROM anita_rooms.web_calls WHERE call_id<>%s AND (state IN ('preparing','active','closing') OR call_id IN (SELECT call_id FROM anita_rooms.recording_jobs WHERE delivery NOT IN ('verified','cancelled','failed','missing_trace')))",(other,))).fetchone())['bytes']
        self.assertFalse(await self.control.reserve(other,used,5*100*1024**2))
        history=SimpleNamespace();media=SimpleNamespace()
        with patch.object(worker,'normalize',new_callable=AsyncMock) as normalize,patch.object(worker,'Processor') as processor:
            await Publisher(self.control,self.store,history,media).process(cid)
        normalize.assert_not_awaited();processor.assert_not_called()
        current=await self.control.get(cid);persisted=self.store.load(manifest.recording_id)
        self.assertEqual((current['capture'],current['delivery'],current['recording_cause']),('missing','failed','capture_not_started'))
        self.assertEqual((persisted.capture,persisted.delivery,persisted.cause),('missing','failed','capture_not_started'))
        self.assertTrue(await self.control.reserve(other,used,5*100*1024**2))
        transport.start.assert_not_called()

    async def test_closed_uncertain_start_does_not_become_never_started(self):
        row,manifest=await self.prepared();cid=str(row['call_id'])
        await self.control.recording(cid,start_intent=True);await self.control.end(cid)
        transport=fake_transport(row)
        await RoomService(self.control,transport).reconcile(cid)
        with patch.object(worker,'normalize',new_callable=AsyncMock) as normalize:
            await Publisher(self.control,self.store,SimpleNamespace(),SimpleNamespace()).process(cid)
        current=await self.control.get(cid);persisted=self.store.load(manifest.recording_id)
        self.assertTrue(current['start_intent']);self.assertIsNone(current['terminal_status'])
        self.assertEqual(current['delivery'],'waiting_capture');self.assertNotEqual(current['capture'],'missing')
        self.assertEqual((persisted.capture,persisted.delivery),('recording','not_requested'))
        normalize.assert_not_awaited();transport.start.assert_not_called()

    async def test_terminal_webhook_cannot_be_undone_by_stale_active_list(self):
        row, _ = await self.prepared()
        cid = str(row['call_id'])
        await self.control.recording(cid, egress_id='EG_test')
        stale = await self.control.get(cid)
        await self.control.terminal_event(uuid4().hex, cid, 'egress_ended', 'EG_test',
                                          egress.EGRESS_COMPLETE, 1234, 123)
        await RoomService(self.control, fake_transport(stale)).observe(stale, egress_info(stale))
        current = await self.control.get(cid)
        self.assertEqual(current['capture'], 'ending')
        self.assertEqual(current['state'], 'closing')
        self.assertEqual(current['terminal_status'], egress.EGRESS_COMPLETE)

    async def test_assigned_room_missing_closes_without_participant_404_and_polls_egress(self):
        row, manifest = await self.prepared()
        cid=str(row['call_id'])
        async with self.control.pool.connection() as conn:
            await conn.execute("INSERT INTO conversations(id,started_at,lifecycle) VALUES(%s,now(),'closed')",(manifest.conversation_id,))
        try:
            await self.control.patch(cid,state='active')
            await self.control.recording(cid,start_intent=True,egress_id='EG_test',capture='active')
            row=await self.control.get(cid)
            transport=fake_transport(row,[egress_info(row)])
            transport.rooms.return_value=[]
            transport.participants.side_effect=RuntimeError('would be room 404')
            service=RoomService(self.control,transport)
            await service.reconcile(cid)
            current=await self.control.get(cid)
            self.assertEqual((current['state'],current['cause']),('closed','room_missing'))
            self.assertIsNone(current['terminal_status'])
            self.assertEqual(current['delivery'],'waiting_capture')
            transport.stop.assert_awaited_once_with('EG_test')
            terminal=egress_info(row,status=egress.EGRESS_COMPLETE)
            terminal.file_results=[SimpleNamespace(filename=row['object_key'],size=4321)]
            transport.egresses.return_value=[terminal]
            await service.reconcile(cid)
            current=await self.control.get(cid)
            self.assertEqual(current['terminal_status'],egress.EGRESS_COMPLETE)
            self.assertEqual(current['expected_size'],4321)
            self.assertEqual(current['capture'],'ending')
            transport.participants.assert_not_called()
            for effect in (transport.create,transport.dispatch,transport.start):effect.assert_not_called()
        finally:
            async with self.control.pool.connection() as conn:
                await conn.execute('DELETE FROM conversations WHERE id=%s',(manifest.conversation_id,))

    async def test_start_timeout_adopts_one_proven_effect_without_second_start(self):
        row, _ = await self.prepared()
        cid = str(row['call_id'])
        transport = fake_transport(row)
        transport.start.side_effect = TimeoutError('effect may have succeeded')
        service = RoomService(self.control, transport)
        with self.assertRaises(TimeoutError):
            await service.reconcile(cid)
        self.assertTrue((await self.control.get(cid))['start_intent'])
        transport.egresses.return_value = [egress_info(row)]
        await service.reconcile(cid)
        self.assertEqual(transport.start.await_count, 1)
        self.assertEqual((await self.control.get(cid))['egress_id'], 'EG_test')
        self.assertEqual((await self.control.get(cid))['capture'], 'active')

    async def test_uncertain_missing_effect_closes_without_blind_start(self):
        row, _ = await self.prepared()
        cid = str(row['call_id'])
        await self.control.recording(cid, start_intent=True)
        transport = fake_transport(row)
        await RoomService(self.control, transport).reconcile(cid)
        current = await self.control.get(cid)
        transport.start.assert_not_awaited()
        self.assertEqual(current['state'], 'closing')
        self.assertEqual(current['capture'], 'unknown')

    async def test_multiple_matching_egresses_close_and_stop_all_owned_producers(self):
        row, _ = await self.prepared()
        cid = str(row['call_id'])
        await self.control.recording(cid, start_intent=True)
        transport = fake_transport(row, [egress_info(row, 'EG_one'), egress_info(row, 'EG_two')])
        service = RoomService(self.control, transport)
        await service.reconcile(cid)
        self.assertEqual((await self.control.get(cid))['state'], 'closing')
        await service.reconcile(cid)
        self.assertEqual({call.args[0] for call in transport.stop.await_args_list}, {'EG_one', 'EG_two'})
        transport.start.assert_not_awaited()
        self.assertIsNone((await self.control.get(cid))['egress_id'])

    async def test_owner_cancellation_between_intent_and_start_prevents_external_start(self):
        row, _ = await self.prepared()
        cid = str(row['call_id'])
        transport = fake_transport(row)
        intent_written, cancelled = asyncio.Event(), asyncio.Event()
        original_recording = self.control.recording

        async def pause_after_intent(call_id, **values):
            result = await original_recording(call_id, **values)
            if values.get('start_intent'):
                intent_written.set()
                await cancelled.wait()
            return result

        with patch.object(self.control, 'recording', side_effect=pause_after_intent):
            task = asyncio.create_task(RoomService(self.control, transport).reconcile(cid))
            try:
                await asyncio.wait_for(intent_written.wait(), 2)
                self.assertTrue(await self.control.end(cid, row['owner'], cancel=True))
                cancelled.set()
                await asyncio.wait_for(task, 2)
            finally:
                cancelled.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        transport.start.assert_not_awaited()
        current = await self.control.get(cid)
        self.assertTrue(current['start_intent'])
        self.assertTrue(current['cancelled'])
        self.assertTrue(current['tombstone'])
        self.assertIsNone(current['egress_id'])

    async def test_polling_terminal_is_durable_and_repeated_poll_preserves_first_result(self):
        row, _ = await self.prepared()
        cid = str(row['call_id'])
        await self.control.recording(cid, start_intent=True)
        await self.control.adopt_egress(cid, 'EG_test')
        row = await self.control.get(cid)
        info = egress_info(row, status=egress.EGRESS_COMPLETE)
        info.file_results = [SimpleNamespace(filename=row['object_key'], size=1234)]
        service = RoomService(self.control, fake_transport(row))
        await service.observe(row, info)
        info.file_results[0].size = 9999
        info.ended_at = 999
        await service.observe(row, info)
        current = await self.control.get(cid)
        self.assertEqual(current['terminal_status'], egress.EGRESS_COMPLETE)
        self.assertEqual(current['expected_size'], 1234)
        self.assertEqual(current['capture'], 'ending')
        self.assertEqual(current['state'], 'closing')
        async with self.control.pool.connection() as conn:
            saved = await (await conn.execute(
                'SELECT count(*) AS count FROM anita_rooms.livekit_events WHERE call_id=%s',
                (cid,))).fetchone()
        self.assertEqual(saved['count'], 1)

    async def test_purge_waits_for_effect_lock_and_refreshes_pre_start_snapshot(self):
        row, manifest = await self.prepared()
        cid = str(row['call_id'])
        first_read, allow_snapshot, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
        reads = 0
        order = []

        async def snapshot_then_refresh(call_id):
            nonlocal reads
            current = await self.control.get(call_id)
            reads += 1
            if reads == 1:
                self.assertFalse(current['start_intent'])
                first_read.set()
                await allow_snapshot.wait()
            return current

        async def end(call_id, **kwargs):
            result = await self.control.end(call_id, **kwargs)
            cancelled.set()
            return result

        proxy = SimpleNamespace(pool=self.control.pool, open=AsyncMock(), initialize=AsyncMock(),
                                close=AsyncMock(), get=AsyncMock(side_effect=snapshot_then_refresh),
                                end=AsyncMock(side_effect=end), patch=self.control.patch,
                                recording=self.control.recording, adopt_egress=self.control.adopt_egress,
                                terminal_event=self.control.terminal_event)
        info = egress_info(row)
        transport = fake_transport(row, [info])

        async def stop(_eid):
            order.append('stop')
            info.status = egress.EGRESS_COMPLETE

        transport.stop.side_effect = stop
        remote = Mock()
        remote.delete_object.side_effect = lambda **_: order.append('delete')
        settings = SimpleNamespace(database_url='injected-isolated-control',
                                   directory=Path(self.temp.name).resolve()/'egress',
                                   s3_endpoint='unused', s3_key='unused', s3_secret='unused', bucket='fixture')
        with patch.object(purge.RoomSettings, 'load', return_value=settings), \
             patch.object(purge, 'Control', return_value=proxy), \
             patch.object(purge, 'Transport', return_value=transport), \
             patch.object(worker, 'remove_decoders', new_callable=AsyncMock), \
             patch('anita.integrations.s3_archive.client', return_value=remote):
            service = RoomService(self.control, transport)
            task = None
            try:
                async with service.effect_lock(cid) as acquired:
                    self.assertTrue(acquired)
                    task = asyncio.create_task(purge.cancel_room(
                        self.store, manifest.recording_id, remove_original=True))
                    await asyncio.wait_for(first_read.wait(), 2)
                    # The producer commits while holding the same external-effect lock.
                    await self.control.recording(cid, start_intent=True)
                    await self.control.adopt_egress(cid, 'EG_test')
                    allow_snapshot.set()
                    await asyncio.wait_for(cancelled.wait(), 2)
                    await asyncio.sleep(.05)
                    self.assertFalse(task.done())
                    transport.stop.assert_not_awaited()
                    remote.delete_object.assert_not_called()
                await asyncio.wait_for(task, 3)
            finally:
                allow_snapshot.set()
                if task and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        self.assertGreaterEqual(reads, 3)
        self.assertEqual(order, ['stop', 'delete'])
        self.assertTrue(self.store.tombstoned(manifest.recording_id))


class TombstonePool:
    def __init__(self, deleted=False):
        self.deleted = deleted

    @asynccontextmanager
    async def connection(self):
        yield self

    async def execute(self, *_args):
        return self

    async def fetchone(self):
        return {'exists': 1} if self.deleted else None


class PublisherFailures(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name).resolve())
        self.manifest = room_manifest(self.store)
        self.row = dict(call_id=self.manifest.call_id, recording_id=self.manifest.recording_id,
                        terminal_status=egress.EGRESS_COMPLETE, cancelled=False, tombstone=False,
                        delivery='waiting_capture', start_intent=True, egress_id='EG_test', expected_size=100,
                        updated_at=datetime.now(timezone.utc))
        self.control = SimpleNamespace(get=AsyncMock(side_effect=lambda _: dict(self.row)),
                                       lease=AsyncMock(return_value='lease-test'),
                                       release=AsyncMock(), recording=AsyncMock(), end=AsyncMock())
        self.pool = TombstonePool()
        self.history = SimpleNamespace(pool=self.pool, get_recording_identity=AsyncMock(
            return_value={'lifecycle': 'closed'}))
        self.media = SimpleNamespace(trace=AsyncMock(return_value={}))
        self.publisher = Publisher(self.control, self.store, self.history, self.media)

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def assert_wait_without_attempt(self, expected):
        # Custody/normalization is complete; gates must consume no upload attempt.
        self.manifest.sha256='a'*64
        self.store.save(self.manifest)
        with patch.object(worker, 'normalize', new_callable=AsyncMock) as normalize, \
             patch.object(worker, 'Processor') as processor:
            await self.publisher.process(self.manifest.call_id)
        normalize.assert_not_awaited()
        processor.assert_not_called()
        persisted = self.store.load(self.manifest.recording_id)
        self.assertEqual(persisted.processing_attempts, 0)
        self.assertEqual(persisted.attempts, 0)
        self.assertTrue(any(c.kwargs.get('delivery') == expected
                            for c in self.control.recording.await_args_list))
        self.control.release.assert_awaited_once()

    async def test_custody_runs_before_pending_history_without_upload_attempt(self):
        self.history.get_recording_identity.return_value={'lifecycle':'active'}
        async def normalized(_store,manifest,_row,_fd):
            manifest.sha256='a'*64
            manifest.channel0_active_frames=manifest.channel1_active_frames=1000
        with patch.object(worker,'normalize',side_effect=normalized) as normalize,patch.object(worker,'Processor') as processor:
            await self.publisher.process(self.manifest.call_id)
        normalize.assert_awaited_once();processor.assert_not_called()
        persisted=self.store.load(self.manifest.recording_id)
        self.assertEqual(persisted.capture,'finalized')
        self.assertEqual(persisted.processing_attempts,1);self.assertEqual(persisted.attempts,0)

    async def assert_published_identity_survives_sql_failure(self,committed_ack_lost):
        import hashlib
        path=self.store.path(self.manifest.recording_id,'audio.wav')
        with wave.open(str(path),'wb') as audio:
            audio.setnchannels(2);audio.setsampwidth(2);audio.setframerate(16000);audio.writeframes(b'\x00'*6400)
        path.chmod(0o600)
        self.manifest.sha256=hashlib.sha256(path.read_bytes()).hexdigest()
        self.manifest.capture='finalized';self.manifest.delivery='pending';self.store.save(self.manifest)
        self.history.get_recording_identity.return_value={'lifecycle':'closed','metadata':{
            'recording':self.manifest.identity,'observability':{'trace_id':self.manifest.trace_id}}}
        published=False;failed=False
        async def publish(*_args,**_kwargs):
            nonlocal published
            published=True
        async def get(_cid):
            nonlocal failed
            if published and not committed_ack_lost and not failed:
                failed=True;raise ConnectionError('sql_read_unavailable')
            return dict(self.row)
        async def recording(_cid,**values):
            nonlocal failed
            if values.get('delivery')=='verified':
                self.row['delivery']='verified'
                if committed_ack_lost and not failed:
                    failed=True;raise ConnectionError('sql_committed_ack_lost')
        self.control.get.side_effect=get;self.control.recording.side_effect=recording
        self.media.upload_url=AsyncMock(return_value={'mediaId':'fixture-media','uploadUrl':None})
        self.media.verify_media=AsyncMock();self.media.publish=AsyncMock(side_effect=publish)
        self.media.verify_observation=AsyncMock()
        await self.publisher.process(self.manifest.call_id)
        self.assertTrue(failed);self.assertTrue(published)
        persisted=self.store.load(self.manifest.recording_id)
        self.assertEqual((persisted.media_id,persisted.attempts,persisted.verified,persisted.delivery),('fixture-media',1,True,'verified'))
        self.assertEqual(persisted.identity,self.manifest.identity)
        self.assertEqual(persisted.cause,'none');self.assertEqual(persisted.delivery_error,'none')
        # A fresh worker sees the durable publication and does not register/upload
        # again; purge can still identify the exact committed media/observation.
        await Publisher(self.control,self.store,self.history,self.media).process(self.manifest.call_id)
        self.media.publish.assert_awaited_once();self.media.upload_url.assert_awaited_once()
        self.assertEqual(self.row['delivery'],'verified')
        self.assertEqual(self.store.load(self.manifest.recording_id).observation_id,self.manifest.observation_id)

    async def test_sql_read_failure_after_publication_keeps_committed_manifest(self):
        await self.assert_published_identity_survives_sql_failure(False)

    async def test_sql_commit_ack_lost_after_publication_keeps_committed_manifest(self):
        await self.assert_published_identity_survives_sql_failure(True)

    async def test_active_history_waits_without_normalization_or_upload_attempt(self):
        self.history.get_recording_identity.return_value = {'lifecycle': 'active'}
        await self.assert_wait_without_attempt('waiting_history')
        self.media.trace.assert_not_awaited()

    async def test_crashed_history_replays_only_own_journal_without_fabricating_root(self):
        self.row['state']='closed'
        self.history.get_recording_identity.side_effect=[{'lifecycle':'active'},{'lifecycle':'abandoned'}]
        self.media.trace.side_effect=MediaError('missing_trace')
        with patch('anita.services.history.recover',new_callable=AsyncMock) as recover:
            await self.assert_wait_without_attempt('waiting_trace')
        self.assertEqual(recover.await_args.kwargs['conversation_ids'],{self.manifest.conversation_id})
        self.media.trace.assert_awaited_once()

    async def test_missing_history_waits_without_media_attempt(self):
        self.history.get_recording_identity.return_value = None
        await self.assert_wait_without_attempt('waiting_history')

    async def test_uningested_root_not_found_waits_without_attempt(self):
        self.media.trace.side_effect = MediaError('not_found')
        await self.assert_wait_without_attempt('waiting_trace')

    async def test_root_pending_waits_without_attempt(self):
        self.media.trace.side_effect = MediaError('missing_trace')
        await self.assert_wait_without_attempt('waiting_trace')

    async def test_history_tombstone_preempts_waiting_active_history(self):
        self.pool.deleted = True
        self.history.get_recording_identity.return_value = {'lifecycle': 'active'}
        await self.publisher.process(self.manifest.call_id)
        self.assertTrue(self.store.tombstoned(self.manifest.recording_id))
        self.control.end.assert_awaited_once_with(self.manifest.call_id, cancel=True)
        self.history.get_recording_identity.assert_not_awaited()
        self.media.trace.assert_not_awaited()
        self.assertEqual(self.store.load(self.manifest.recording_id).processing_attempts, 0)

    async def test_tombstone_during_normalization_prevents_processor_and_manifest_commit(self):
        async def normalize(_store, manifest, _row, _lock_fd=None):
            self.store.tombstone(manifest.recording_id)
            manifest.sha256 = 'a' * 64
            manifest.channel0_active_frames = manifest.channel1_active_frames = 500
        with patch.object(worker, 'normalize', side_effect=normalize), \
             patch.object(worker, 'Processor') as processor:
            await self.publisher.process(self.manifest.call_id)
        processor.assert_not_called()
        self.assertTrue(self.store.tombstoned(self.manifest.recording_id))
        self.assertEqual(self.store.load(self.manifest.recording_id).sha256, '')
        self.control.release.assert_awaited_once()

    async def test_processing_exhausted_at_five_is_durable_and_does_not_respawn(self):
        self.manifest.processing_attempts = 5
        self.store.save(self.manifest)

        async def persist_terminal(_cid, **values):
            # Simulate the durable control update across two scheduler passes.
            self.row.update({key: value for key, value in values.items() if key != 'fence'})

        self.control.recording.side_effect = persist_terminal
        with patch.object(worker, 'normalize', new_callable=AsyncMock) as normalize, \
             patch.object(worker, 'Processor') as processor:
            await self.publisher.process(self.manifest.call_id)
            await self.publisher.process(self.manifest.call_id)
        self.assertEqual(self.row['delivery'], 'failed')
        self.assertEqual(self.row['cause'], 'processing_exhausted')
        normalize.assert_not_awaited()
        processor.assert_not_called()
        self.control.lease.assert_awaited_once()
        self.control.release.assert_awaited_once()
        self.assertEqual(self.store.load(self.manifest.recording_id).processing_attempts, 5)
        self.assertEqual(self.store.load(self.manifest.recording_id).attempts, 0)


class MediaCleanupFailures(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name).resolve())
        self.manifest = room_manifest(self.store)
        self.settings = RoomSettings('unused', 'ws://127.0.0.1', 'key', 'secret', 'x'*32,
                                     Path(self.temp.name).resolve()/'egress', 'unused', 'unused', 'key', 'secret')

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_normalization_deadline_kills_and_reaps_child_process_group(self):
        class Process:
            pid = 314159
            returncode = None
            def communicate(self):
                return object()
            async def wait(self):
                self.returncode = -9
        process = Process()
        with patch.object(worker.asyncio, 'create_subprocess_exec', AsyncMock(return_value=process)) as spawn, \
             patch.object(worker.asyncio, 'wait_for', AsyncMock(side_effect=TimeoutError)), \
             patch.object(worker, 'remove_decoders', new_callable=AsyncMock) as remove_decoders, \
             patch.object(worker.os, 'killpg') as kill:
            with self.assertRaises(TimeoutError):
                await worker.normalize(self.store, self.manifest, {'expected_size': 100})
        self.assertTrue(spawn.call_args.kwargs['start_new_session'])
        kill.assert_called_once_with(process.pid, signal.SIGKILL)
        self.assertEqual(process.returncode, -9)
        remove_decoders.assert_awaited_once_with(self.manifest.recording_id)

    async def test_tombstone_during_backup_upload_removes_new_remote_original(self):
        backup = self.settings.directory/'backup'/self.manifest.object_key
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b'private-fixture-only')
        remote = Mock()
        remote.get_object.side_effect = RuntimeError('offline')
        remote.put_object.side_effect = lambda **_: self.store.tombstone(self.manifest.recording_id)
        with patch.object(room_media, 'client', return_value=remote), \
             patch.object(room_media, 'object_hash') as object_hash:
            with self.assertRaisesRegex(ValueError, 'cancelled'):
                room_media.original(self.store, self.manifest, self.settings, backup.stat().st_size)
        remote.delete_object.assert_called_once_with(Bucket=self.settings.bucket, Key=self.manifest.object_key)
        object_hash.assert_not_called()
        self.assertFalse(self.store.path(self.manifest.recording_id, 'original.tmp').exists())
        self.assertFalse(self.store.path(self.manifest.recording_id, 'original.ogg').exists())

    async def test_old_terminal_absent_from_list_egress_can_be_purged(self):
        row = dict(call_id=self.manifest.call_id, recording_id=self.manifest.recording_id,
                   egress_id='EG_test', start_intent=True, terminal_status=egress.EGRESS_COMPLETE)
        control = SimpleNamespace(open=AsyncMock(), initialize=AsyncMock(),
                                  get=AsyncMock(return_value=row), end=AsyncMock(), close=AsyncMock())
        transport = fake_transport({'participant_identity': 'operator-test', 'agent_identity': 'agent-test'})
        remote = Mock()
        @asynccontextmanager
        async def acquired(_service, _cid):
            yield True

        with patch.object(purge.RoomSettings, 'load', return_value=self.settings), \
             patch.object(purge, 'Control', return_value=control), \
             patch.object(purge, 'Transport', return_value=transport), \
             patch.object(purge.RoomService, 'effect_lock', acquired), \
             patch.object(purge.RoomService, '_reconcile', AsyncMock()), \
             patch.object(worker, 'remove_decoders', new_callable=AsyncMock) as remove_decoders, \
             patch('anita.integrations.s3_archive.client', return_value=remote):
            await asyncio.wait_for(purge.cancel_room(self.store, self.manifest.recording_id,
                                                    remove_original=True), 2)
        self.assertTrue(self.store.tombstoned(self.manifest.recording_id))
        remove_decoders.assert_awaited_once_with(self.manifest.recording_id)
        remote.delete_object.assert_called_once_with(Bucket=self.settings.bucket, Key=self.manifest.object_key)

    async def test_malformed_original_is_rejected_before_converter(self):
        for streams in ([], [{'codec_name': 'opus', 'channels': 1}],
                        [{'codec_name': 'pcm_s16le', 'channels': 2}],
                        [{'codec_name': 'opus', 'channels': 2}] * 2):
            with self.subTest(streams=streams):
                probe = SimpleNamespace(stdout=json.dumps({
                    'streams': streams, 'format': {'duration': '.1'}}).encode())
                with patch.object(room_media, 'run_decoder', return_value=probe) as decode:
                    with self.assertRaisesRegex(ValueError, '^original_format_invalid$'):
                        room_media.normalize(self.store, self.manifest)
                decode.assert_called_once()
                self.assertEqual(decode.call_args.args[0][0], 'ffprobe')
                self.assertFalse(self.store.path(self.manifest.recording_id, 'normalized.tmp.wav').exists())
                self.assertFalse(self.store.path(self.manifest.recording_id, 'audio.wav').exists())

    async def test_tombstone_during_pcm_scan_does_not_commit_normalized_audio(self):
        rid = self.manifest.recording_id
        real_open = wave.open
        output = io.BytesIO()
        with real_open(output, 'wb') as audio:
            audio.setnchannels(2)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\x00\x04\x00\x04' * 1600)
        fixture = output.getvalue()
        self.store.path(rid, 'original.ogg').write_bytes(b'fake-opus')

        def command(args, directory):
            self.assertEqual(Path(directory), self.store.directory(rid))
            if args[0] == 'ffprobe':
                return SimpleNamespace(stdout=json.dumps({'streams': [{'codec_name': 'opus', 'channels': 2}],
                                                          'format': {'duration': '.1'}}).encode())
            Path(args[-1]).write_bytes(fixture)
            Path(args[-1]).chmod(0o600)
            return SimpleNamespace(returncode=0)

        class ScanningAudio:
            def __init__(self, actual): self.actual = actual
            def __enter__(self): return self
            def __exit__(self, *args): self.actual.close()
            def readframes(inner, count):
                self.store.tombstone(rid)
                return inner.actual.readframes(count)

        # inspect_wav executes before the scan; only the later scan injects deletion.
        opened = 0
        def raced_open(*args, **kwargs):
            nonlocal opened
            actual = real_open(*args, **kwargs)
            opened += 1
            return actual if opened == 1 else ScanningAudio(actual)

        with patch.object(room_media, 'run_decoder', side_effect=command), \
             patch.object(wave, 'open', side_effect=raced_open):
            try:
                room_media.normalize(self.store, self.manifest)
            except ValueError as error:
                self.assertEqual(str(error), 'cancelled')
        self.assertTrue(self.store.tombstoned(rid))
        self.assertFalse(self.store.path(rid, 'audio.wav').exists(),
                         'normalization must not commit bytes after observing a tombstone')


class WorkerIsolationFailures(unittest.IsolatedAsyncioTestCase):
    async def test_call_b_closes_while_call_a_publication_is_blocked(self):
        entered, closed = asyncio.Event(), asyncio.Event()
        forever = asyncio.Event()
        control = SimpleNamespace(open=AsyncMock(), initialize=AsyncMock(), close=AsyncMock(),
                                  calls=AsyncMock(return_value=[{'call_id': 'call-a'}, {'call_id': 'call-b'}]))
        history = SimpleNamespace(open=AsyncMock(), initialize=AsyncMock(), close=AsyncMock())
        transport = SimpleNamespace(close=AsyncMock())
        handlers = {}

        async def blocked_publish(_publisher, cid):
            if cid == 'call-a':
                entered.set()
                await forever.wait()

        async def close_b(_service, cid):
            if cid == 'call-b': closed.set()

        @asynccontextmanager
        async def media(*_args, **_kwargs): yield object()

        loop = asyncio.get_running_loop()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(worker.os, 'umask'), \
             patch.object(worker, 'load_environment'), patch.object(worker, 'load_dotenv'), \
             patch.object(worker.RoomSettings, 'load', return_value=SimpleNamespace(database_url='isolated',media_origin='http://localhost:9090')), \
             patch.object(worker, 'get_settings', return_value=SimpleNamespace(recording_directory=Path(directory).resolve(),
                 langfuse_base_url='unused', langfuse_public_key='unused', langfuse_secret_key='unused')), \
             patch.object(worker, 'Control', return_value=control), \
             patch.object(worker, 'HistoryPostgres', return_value=history), \
             patch.object(worker, 'Transport', return_value=transport), \
             patch.object(worker, 'LangfuseMedia', side_effect=media), \
             patch.object(worker, 'application', return_value=object()), \
             patch.object(worker.web, 'AppRunner', return_value=SimpleNamespace(setup=AsyncMock(), cleanup=AsyncMock())), \
             patch.object(worker.web, 'TCPSite', return_value=SimpleNamespace(start=AsyncMock())), \
             patch.object(worker.Publisher, 'process', blocked_publish), \
             patch.object(worker.RoomService, 'reconcile', close_b), \
             patch.object(loop, 'add_signal_handler', side_effect=lambda sig, callback: handlers.setdefault(sig, callback)):
            task = asyncio.create_task(worker.run())
            try:
                await asyncio.wait_for(entered.wait(), 2)
                await asyncio.wait_for(closed.wait(), 2)
                self.assertFalse(task.done())
            finally:
                if signal.SIGTERM in handlers: handlers[signal.SIGTERM]()
                else: task.cancel()
                await asyncio.wait_for(task, 2)
        control.close.assert_awaited_once()
        transport.close.assert_awaited_once()
