"""Private RTC join admission: signed native SIP only, never browser capabilities."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from unittest.mock import AsyncMock,patch
from uuid import uuid4
import jwt
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from livekit import api
from livekit.protocol import room,agent_dispatch
from anita.rooms.config import RoomSettings
from anita.rooms.sip import SIPSettings,SIPRejected
from anita.rooms.sip_proxy import verify,application,ensure_room
from anita.rooms.repository import Control

SETTINGS=RoomSettings('unused','ws://127.0.0.1:7880','fixture-key','fixture-secret-'+'x'*32,'x'*32,Path('/private/tmp'),'', '', '', '')
ALLOW=SIPSettings(frozenset(['ST_fixture']),frozenset(['SDR_fixture']))


def token(**override):
    payload={'iss':SETTINGS.key,'sub':'sip-private-caller','kind':'sip','exp':int(time.time())+60,
        'video':{'roomJoin':True,'room':'native-private-room'},
        'attributes':{'sip.trunkID':'ST_fixture','sip.ruleID':'SDR_fixture','sip.callID':'SCL_fixture'},
        'roomConfig':{'agents':[{'agentName':'anita-voz'}]}}
    payload.update(override)
    return jwt.encode(payload,SETTINGS.secret,algorithm='HS256')


class TokenValidation(unittest.TestCase):
    def test_native_claims_keep_exact_agent_configuration(self):
        claims,key=verify(token(),SETTINGS,ALLOW)
        self.assertEqual(claims.video.room,'native-private-room');self.assertEqual(len(key),64)
        self.assertEqual(claims.room_config.agents[0].agent_name,'anita-voz')
    def test_web_unsigned_expired_wrong_issuer_and_attributes_rejected(self):
        invalid=[token(kind='standard'),token(exp=int(time.time())-1),token(iss='foreign'),
            token(attributes={'sip.trunkID':'ST_foreign','sip.ruleID':'SDR_fixture','sip.callID':'SCL_fixture'}),
            token(attributes={}),token(roomConfig={'agents':[{'agentName':'foreign'}]}),token(roomConfig={}),
            jwt.encode({'kind':'sip','exp':int(time.time())+60},'',algorithm='none')]
        for value in invalid:
            with self.subTest(value=value[-8:]),self.assertRaises(SIPRejected):verify(value,SETTINGS,ALLOW)


class ProxyHTTP(unittest.IsolatedAsyncioTestCase):
    async def test_rejected_tokens_and_arbitrary_paths_never_create(self):
        transport=AsyncMock();control=AsyncMock()
        client=TestClient(TestServer(application(control,transport,SETTINGS)));await client.start_server()
        try:
            with patch('anita.rooms.sip_proxy.SIPSettings.load',return_value=ALLOW),patch('anita.rooms.sip_proxy.ensure_room',new=AsyncMock()) as ensure:
                for value in (token(kind='standard'),token(exp=0),'unsigned'):
                    response=await client.get('/rtc/validate',params={'access_token':value});self.assertEqual(response.status,401)
                response=await client.get('/twirp/livekit.RoomService/CreateRoom',params={'access_token':token()});self.assertEqual(response.status,404)
                response=await client.post('/rtc',params={'access_token':token()});self.assertEqual(response.status,404)
                response=await client.get('/rtc',params={'access_token':token(),'room':'foreign'});self.assertEqual(response.status,401)
                ensure.assert_not_called();transport.client.room.create_room.assert_not_called()
        finally:await client.close()
    async def test_valid_join_validation_forwards_only_fixed_upstream(self):
        upstream=web.Application();seen=[]
        async def validate(request):seen.append(request.path);return web.Response(text='success')
        upstream.router.add_get('/rtc/validate',validate)
        server=TestServer(upstream);await server.start_server()
        settings=RoomSettings('unused',str(server.make_url('')).replace('http:','ws:'),'fixture-key','fixture-secret-'+'x'*32,'x'*32,Path('/private/tmp'),'','','','')
        client=TestClient(TestServer(application(AsyncMock(),AsyncMock(),settings)));await client.start_server()
        try:
            with patch('anita.rooms.sip_proxy.SIPSettings.load',return_value=ALLOW),patch('anita.rooms.sip_proxy.ensure_room',new=AsyncMock()) as ensure:
                response=await client.get('/rtc/validate',params={'access_token':token()});self.assertEqual(response.status,200);self.assertEqual(await response.text(),'success')
                ensure.assert_awaited_once();self.assertEqual(seen,['/rtc/validate'])
        finally:await client.close();await server.close()


@unittest.skipUnless(os.getenv('HISTORY_TEST_DATABASE_URL'),'requires isolated PostgreSQL')
class DurableNativeCreation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.control=Control(os.environ['HISTORY_TEST_DATABASE_URL']);await self.control.open();await self.control.initialize()
        self.name='native-'+uuid4().hex
        self.claims,self.key=verify(token(video={'roomJoin':True,'room':self.name},
            attributes={'sip.trunkID':'ST_fixture','sip.ruleID':'SDR_fixture','sip.callID':'SCL_'+uuid4().hex}),SETTINGS,ALLOW)
    async def asyncTearDown(self):
        async with self.control.pool.connection() as conn:await conn.execute('DELETE FROM anita_rooms.sip_join_intents WHERE transport_key=%s',(self.key,))
        await self.control.close()
    async def test_repeated_validation_adopts_once_then_never_recreates_deleted_room(self):
        transport=AsyncMock();transport.rooms.return_value=[]
        room=SimpleNamespace(name=self.name,sid='RM_fixture',metadata=json.dumps({'sip_join_key':self.key},sort_keys=True))
        transport.client.room.create_room.return_value=room
        await ensure_room(self.control,transport,self.claims,self.key)
        transport.rooms.return_value=[room];await ensure_room(self.control,transport,self.claims,self.key)
        self.assertEqual(transport.client.room.create_room.await_count,1)
        request=transport.client.room.create_room.await_args.args[0];self.assertEqual(request.agents[0].agent_name,'anita-voz')
        transport.rooms.return_value=[]
        with self.assertRaisesRegex(SIPRejected,'creation_uncertain'):await ensure_room(self.control,transport,self.claims,self.key)
        self.assertEqual(transport.client.room.create_room.await_count,1)
    async def test_uncertain_create_survives_process_without_blind_retry(self):
        transport=AsyncMock();transport.rooms.return_value=[];transport.client.room.create_room.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):await ensure_room(self.control,transport,self.claims,self.key)
        transport.client.room.create_room.reset_mock()
        with self.assertRaisesRegex(SIPRejected,'creation_uncertain'):await ensure_room(self.control,transport,self.claims,self.key)
        transport.client.room.create_room.assert_not_called()
