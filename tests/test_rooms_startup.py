"""Accepted effects with lost responses are adopted after a new reconciler starts."""
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4
from anita.rooms.repository import Control
from anita.rooms.service import RoomService


@unittest.skipUnless(os.getenv('HISTORY_TEST_DATABASE_URL'),'requires isolated PostgreSQL')
class StartupRecovery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.control=Control(os.environ['HISTORY_TEST_DATABASE_URL']);await self.control.open();await self.control.initialize()
        self.call=await self.control.create(uuid4().hex,str(uuid4()));self.cid=str(self.call['call_id'])
        await self.control.reserve(self.cid,100*1024**3)
    async def asyncTearDown(self):
        async with self.control.pool.connection() as conn:
            await conn.execute('DELETE FROM anita_rooms.web_calls WHERE call_id=%s',(self.cid,))
        await self.control.close()
    async def exercise(self,fault):
        rooms=[];dispatches=[]
        transport=SimpleNamespace(rooms=AsyncMock(side_effect=lambda _:list(rooms)),
            dispatches=AsyncMock(side_effect=lambda _:list(dispatches)),participants=AsyncMock(return_value=[]))
        async def create(row):
            item=SimpleNamespace(sid='RM_recovered',metadata=json.dumps({'call_id':self.cid}));rooms.append(item)
            if fault=='room':raise TimeoutError('response_lost')
            return item
        async def dispatch(row):
            item=SimpleNamespace(id='AD_recovered',agent_name='anita-voz',metadata=json.dumps({'call_id':self.cid}));dispatches.append(item)
            if fault=='dispatch':raise TimeoutError('response_lost')
            return item
        transport.create=AsyncMock(side_effect=create);transport.dispatch=AsyncMock(side_effect=dispatch)
        with self.assertRaises(TimeoutError):await RoomService(self.control,transport).reconcile(self.cid)
        # A different service object represents process restart; effects remain external.
        await RoomService(self.control,transport).reconcile(self.cid)
        row=await self.control.get(self.cid)
        self.assertEqual(row['room_sid'],'RM_recovered');self.assertEqual(row['dispatch_id'],'AD_recovered')
        self.assertEqual(transport.create.await_count,1);self.assertEqual(transport.dispatch.await_count,1)
        self.assertIsNone(row['conversation_id']);self.assertIsNone(row['job_id'])
    async def test_room_accepted_response_lost_then_restart(self):await self.exercise('room')
    async def test_dispatch_accepted_response_lost_then_restart(self):await self.exercise('dispatch')
