"""Control claims, replay and authorization against isolated PostgreSQL only."""
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
from unittest.mock import AsyncMock,patch
from aiohttp.test_utils import TestClient,TestServer
from anita.rooms.repository import Control
from anita.rooms.api import application
from anita.rooms.config import RoomSettings
from anita.recordings.store import Store,RoomManifest,Manifest,private_directory


class ManifestTests(unittest.TestCase):
    def test_strict_v2_roundtrip_without_loosening_v1(self):
        with tempfile.TemporaryDirectory() as root:
            store=Store(Path(root).resolve());rid=str(uuid4());cid=str(uuid4());call=str(uuid4())
            private_directory(store.directory(rid))
            m=RoomManifest(rid,cid,'1'*32,'2'*16,'3'*16,call_id=call,room_name='opaque-room',
                user_identity='opaque-user',agent_identity='opaque-agent',object_key=f'rooms/{call}/{rid}/original.ogg')
            store.save(m);self.assertEqual(store.load(rid),m)
            with self.assertRaises(ValueError):Manifest(rid,cid,'1'*32,'2'*16,'3'*16,source='livekit_room').validate()
            m.object_key='../escape'
            with self.assertRaises(ValueError):store.save(m)

    def test_config_hides_secrets(self):
        value=RoomSettings('sql-secret','ws://127.0.0.1','key-secret','api-secret','control-secret',Path('/tmp'),'http://localhost','http://seaweed','s3key-secret','s3-secret')
        self.assertNotIn('secret',repr(value))


@unittest.skipUnless(os.getenv('HISTORY_TEST_DATABASE_URL'),'requires isolated PostgreSQL')
class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.control=Control(os.environ['HISTORY_TEST_DATABASE_URL']);await self.control.open();await self.control.initialize()
        self.owner=uuid4().hex;self.ids=[]
        self.directory=tempfile.TemporaryDirectory()
    async def asyncTearDown(self):
        async with self.control.pool.connection() as conn:
            for cid in self.ids:
                await conn.execute('DELETE FROM anita_rooms.livekit_events WHERE call_id=%s',(cid,))
                await conn.execute('DELETE FROM anita_rooms.recording_jobs WHERE call_id=%s',(cid,))
                await conn.execute('DELETE FROM anita_rooms.web_calls WHERE call_id=%s',(cid,))
        await self.control.close()
        self.directory.cleanup()
    async def new(self):
        intent=str(uuid4());row=await self.control.create(self.owner,intent);self.ids.append(row['call_id'])
        await self.control.reserve(str(row['call_id']),100*1024**3)
        return row,intent

    async def test_capacity_refusal_keeps_pending_and_prevents_claim(self):
        row,intent=await self.new();other=await self.control.create(self.owner,str(uuid4()));cid=str(other['call_id']);self.ids.append(cid)
        self.assertFalse(await self.control.reserve(cid,10))
        self.assertIsNone(await self.control.claim(cid,'must-not-open-model',other['room_name']))
        self.assertIsNotNone(await self.control.get(str(row['call_id'])))

    async def test_api_crash_before_admission_cannot_dispatch(self):
        from anita.rooms.service import RoomService
        row=await self.control.create(self.owner,str(uuid4()));cid=str(row['call_id']);self.ids.append(cid)
        transport=AsyncMock()
        await RoomService(self.control,transport).reconcile(cid)
        transport.create.assert_not_called();transport.dispatch.assert_not_called();transport.start.assert_not_called()
    async def test_idempotency_owner_and_claim_before_history(self):
        row,intent=await self.new();again=await self.control.create(self.owner,intent)
        self.assertEqual(row['call_id'],again['call_id']);self.assertIsNone(await self.control.get(str(row['call_id']),uuid4().hex))
        a=await self.control.claim(str(row['call_id']),'job-a',row['room_name'])
        b=await self.control.claim(str(row['call_id']),'job-b',row['room_name'])
        self.assertIsNotNone(a);self.assertIsNone(b)
        self.assertIsNone(a['conversation_id'])
    async def test_close_cannot_reopen_or_steal_expired_claim(self):
        row,_=await self.new();cid=str(row['call_id'])
        await self.control.claim(cid,'job-one',row['room_name']);await self.control.end(cid)
        await self.control.patch(cid,state='active')
        self.assertEqual((await self.control.get(cid))['state'],'closing')
        self.assertIsNone(await self.control.claim(cid,'job-two',row['room_name']))
    async def test_lease_fencing_and_terminal_webhook_durable(self):
        row,_=await self.new();cid=str(row['call_id']);rid=str(uuid4())
        async with self.control.pool.connection() as conn:
            await conn.execute('INSERT INTO anita_rooms.recording_jobs(recording_id,call_id,egress_id,object_key) VALUES(%s,%s,%s,%s)',(rid,cid,'EG_test','rooms/'+cid+'/'+rid+'/original.ogg'))
        token=await self.control.lease(cid);self.assertIsNone(await self.control.lease(cid))
        await self.control.recording(cid,fence=str(uuid4()),delivery='verified')
        self.assertEqual((await self.control.get(cid))['delivery'],'waiting_capture')
        await self.control.terminal_event('event-'+uuid4().hex,cid,'egress_ended','EG_test',3,1234,999)
        self.assertEqual((await self.control.get(cid))['terminal_status'],3)
        await self.control.recording(cid,capture='active')
        self.assertEqual((await self.control.get(cid))['capture'],'ending')
        self.assertFalse(await self.control.retry(cid,rid))
        await self.control.release(cid,token)
        await self.control.recording(cid,delivery='missing_trace')
        self.assertTrue(await self.control.retry(cid,rid))
        self.assertEqual((await self.control.get(cid))['delivery'],'waiting_capture')
        await self.control.end(cid,cancel=True)
        self.assertFalse(await self.control.retry(cid,rid))
        await self.control.recording(cid,fence=token,delivery='verified')
        self.assertEqual((await self.control.get(cid))['delivery'],'cancelled')
    async def test_api_cross_owner_no_privileges_and_no_raw_event(self):
        settings=RoomSettings('unused','ws://127.0.0.1:7880','key','secret','x'*32,Path(self.directory.name).resolve(),'unused','unused','unused','unused')
        transport=AsyncMock();service=AsyncMock()
        client=TestClient(TestServer(application(self.control,transport,service,settings)));await client.start_server()
        try:
            denied=await client.post('/calls');self.assertEqual(denied.status,401)
            headers={'X-Anita-Control':'x'*32,'X-Anita-Owner':self.owner,'Idempotency-Key':str(uuid4())}
            # Authorization is independent of ambient fixture disk usage. The
            # admission refusal/crash paths have dedicated tests above.
            with patch('anita.rooms.admission.admit',new_callable=AsyncMock):
                response=await client.post('/calls',headers=headers)
            self.assertEqual(response.status,200)
            body=await response.json();cid=body['call_id'];self.ids.append(cid)
            self.assertNotIn('participantToken',body);self.assertNotIn('owner',body)
            headers['X-Anita-Owner']=uuid4().hex
            denied=await client.post('/calls/'+cid+'/end',headers=headers);self.assertEqual(denied.status,404)
            self.assertEqual((await self.control.get(cid))['state'],'preparing')
            spoof=await client.post('/api/livekit/events',json={'event':'egress_ended','secret':'sentinel'})
            self.assertEqual(spoof.status,401)
        finally:await client.close()
