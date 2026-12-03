"""Authorization before effects, atomic replay fencing, and metadata privacy."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch
from uuid import uuid4
from livekit.protocol import models,agent,agent_dispatch
from anita.rooms.sip import SIPSettings,SIPRejected,SIPIdentity,authenticate,opaque
from anita.rooms.repository import Control
from anita.rooms.livekit import Transport
from scripts.sip_client import digest,ulaw,frames


def facts():
    room=models.Room(name='room-+15555550199',sid='RM_test')
    p=models.ParticipantInfo(identity='caller-+15555550199',sid='PA_test',kind=models.ParticipantInfo.SIP,
        attributes={'sip.trunkID':'ST_fixture','sip.ruleID':'SDR_fixture','sip.callID':'SCL_fixture','sip.callStatus':'ringing',
        'sip.phoneNumber':'+15555550199','sip.trunkPhoneNumber':'+15555550100'})
    d=agent_dispatch.AgentDispatch(id='AD_test',room=room.name,agent_name='anita-voz')
    job=agent.Job(id='AJ_test',dispatch_id=d.id,room=room)
    return room,p,d,job


class SIPAuthorization(unittest.TestCase):
    def test_disabled_and_empty_allowlists_fail_closed(self):
        for env in ({},{'ANITA_SIP_ENABLED':'true'},{'ANITA_SIP_ENABLED':'true','ANITA_SIP_TRUNK_IDS':'ST_a','ANITA_SIP_RULE_IDS':'SDR_a,bogus'}):
            with patch.dict(os.environ,env,clear=True),self.assertRaises(SIPRejected):SIPSettings.load()
    def test_only_server_kind_attributes_dispatch_authorize(self):
        room,p,d,job=facts();settings=SIPSettings(frozenset(['ST_fixture']),frozenset(['SDR_fixture']))
        identity=authenticate(settings,room,[p],[d],job)
        self.assertEqual(len(identity.transport_key),64)
        self.assertNotIn('1555555',repr(identity));self.assertNotIn('1555555',opaque(room.name))
        for field,value in [('sip.trunkID','ST_foreign'),('sip.ruleID','SDR_foreign'),('sip.callID',''),('sip.callStatus','hangup')]:
            previous=p.attributes[field];p.attributes[field]=value
            with self.assertRaises(SIPRejected):authenticate(settings,room,[p],[d],job)
            p.attributes[field]=previous
        p.kind=models.ParticipantInfo.STANDARD
        with self.assertRaises(SIPRejected):authenticate(settings,room,[p],[d],job)
        p.kind=models.ParticipantInfo.SIP
        with self.assertRaises(SIPRejected):authenticate(settings,room,[p,p],[d],job)
        job.dispatch_id='AD_foreign'
        with self.assertRaises(SIPRejected):authenticate(settings,room,[p],[d],job)
    def test_no_token_even_for_same_owner(self):
        transport=object.__new__(Transport)
        with self.assertRaisesRegex(ValueError,'sip_token_forbidden'):transport.token({'origin':'sip'})
    def test_fixture_codec_and_digest(self):
        self.assertEqual(ulaw(0),255);self.assertEqual(len(frames(seconds=.04)),2)
        result=digest('Digest realm="test", nonce="nonce", qop="auth"','user','password','sip:fixture')
        self.assertIn('qop=auth',result);self.assertNotIn('password',result)


@unittest.skipUnless(os.getenv('HISTORY_TEST_DATABASE_URL'),'requires isolated PostgreSQL')
class SIPAdoption(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.control=Control(os.environ['HISTORY_TEST_DATABASE_URL']);await self.control.open();await self.control.initialize()
        self.ids=[]
    async def asyncTearDown(self):
        async with self.control.pool.connection() as conn:
            for cid in self.ids:
                await conn.execute('DELETE FROM anita_rooms.livekit_events WHERE call_id=%s',(cid,))
                await conn.execute('DELETE FROM anita_rooms.recording_jobs WHERE call_id=%s',(cid,))
                await conn.execute('DELETE FROM anita_rooms.web_calls WHERE call_id=%s',(cid,))
        await self.control.close()
    def identity(self):
        return SIPIdentity('sip-room-'+uuid4().hex,'sip-user-'+uuid4().hex,'RM_'+uuid4().hex,'AD_'+uuid4().hex,uuid4().hex*2)
    async def test_concurrent_duplicate_one_reservation_claim_and_no_web_claim(self):
        identity=self.identity()
        rows=await asyncio.gather(*(self.control.adopt_sip(identity,'AJ_'+uuid4().hex,100*1024**3) for _ in range(2)))
        owned=[r for r in rows if r];self.assertEqual(len(owned),1);row=owned[0];cid=str(row['call_id']);self.ids.append(cid)
        self.assertEqual(row['origin'],'sip');self.assertIsNotNone(row['claim_token']);self.assertIsNone(row['conversation_id'])
        self.assertIsNone(await self.control.claim(cid,'AJ_thief',identity.room_name))
        self.assertIsNone(await self.control.adopt_sip(identity,'AJ_replay',100*1024**3))
        await self.control.end(cid)
        self.assertIsNone(await self.control.adopt_sip(identity,'AJ_after_close',100*1024**3))
    async def test_same_native_identity_simultaneous_rooms_and_later_call(self):
        from dataclasses import replace
        native='sip-caller-'+uuid4().hex
        identities=[replace(self.identity(),participant_identity=native) for _ in range(3)]
        rows=await asyncio.gather(*(self.control.adopt_sip(identity,'AJ_'+uuid4().hex,100*1024**3) for identity in identities[:2]))
        self.ids.extend(str(row['call_id']) for row in rows)
        self.assertEqual(len({row['room_name'] for row in rows}),2)
        self.assertTrue(all(row['participant_identity']==native for row in rows))
        self.assertEqual(len({row['claim_token'] for row in rows}),2)
        await self.control.end(self.ids[0]);await self.control.patch(self.ids[0],state='closed')
        later=await self.control.adopt_sip(identities[2],'AJ_'+uuid4().hex,100*1024**3)
        self.ids.append(str(later['call_id']));self.assertEqual(later['participant_identity'],native)
        self.assertIsNone(await self.control.adopt_sip(identities[0],'AJ_'+uuid4().hex,100*1024**3))
        # Same identity never grants another room's web claim.
        self.assertIsNone(await self.control.claim(self.ids[1],'AJ_'+uuid4().hex,identities[0].room_name))

    async def test_web_identity_global_uniqueness_preserved(self):
        from psycopg.errors import UniqueViolation
        first=await self.control.create('fixture-'+uuid4().hex,str(uuid4()))
        second=await self.control.create('fixture-'+uuid4().hex,str(uuid4()))
        self.ids.extend((str(first['call_id']),str(second['call_id'])))
        async with self.control.pool.connection() as conn:
            with self.assertRaises(UniqueViolation):
                async with conn.transaction():
                    await conn.execute('UPDATE anita_rooms.web_calls SET participant_identity=%s WHERE call_id=%s',
                        (first['participant_identity'],second['call_id']))
        self.assertNotEqual((await self.control.get(self.ids[0]))['participant_identity'],
            (await self.control.get(self.ids[1]))['participant_identity'])

    async def test_signed_sip_webhook_bye_and_disconnect_have_distinct_causes(self):
        import base64
        from livekit import api
        from aiohttp.test_utils import TestClient,TestServer
        from anita.rooms.api import application
        from anita.rooms.config import RoomSettings
        with tempfile.TemporaryDirectory() as root:
            settings=RoomSettings('unused','ws://127.0.0.1:7880','fixture-key','fixture-secret','x'*32,
                Path(root).resolve(),'unused','unused','unused','unused')
            client=TestClient(TestServer(application(self.control,AsyncMock(),AsyncMock(),settings)))
            await client.start_server()
            try:
                for reason,cause in (('CLIENT_INITIATED','sip_bye'),('CONNECTION_TIMEOUT','participant_disconnected')):
                    identity=self.identity();row=await self.control.adopt_sip(identity,'AJ_'+uuid4().hex,100*1024**3)
                    cid=str(row['call_id']);self.ids.append(cid)
                    body=json.dumps({'id':'EV_'+uuid4().hex,'event':'participant_left',
                        'room':{'name':identity.room_name},'participant':{'identity':identity.participant_identity,'disconnectReason':reason}})
                    checksum=base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
                    token=api.AccessToken(settings.key,settings.secret).with_sha256(checksum).to_jwt()
                    response=await client.post('/api/livekit/events',data=body,headers={'Authorization':token})
                    self.assertEqual(response.status,204)
                    updated=await self.control.get(cid)
                    self.assertEqual(updated['state'],'closing');self.assertEqual(updated['cause'],cause)
                    # Web-owned API still cannot access the SIP call.
                    denied=await client.get('/calls/'+cid,headers={'X-Anita-Control':'x'*32,'X-Anita-Owner':row['owner']})
                    self.assertEqual(denied.status,404)
            finally:await client.close()

    async def test_sip_duration_timeout_is_not_bye(self):
        from anita.rooms.service import RoomService
        identity=self.identity();row=await self.control.adopt_sip(identity,'AJ_'+uuid4().hex,100*1024**3)
        cid=str(row['call_id']);self.ids.append(cid)
        await self.control.patch(cid,state='active')
        async with self.control.pool.connection() as conn:
            await conn.execute("UPDATE anita_rooms.web_calls SET created_at=now()-interval '31 minutes' WHERE call_id=%s",(cid,))
        transport=AsyncMock();transport.rooms.return_value=[SimpleNamespace(sid=identity.room_sid)]
        transport.participants.return_value=[SimpleNamespace(identity=identity.participant_identity)]
        await RoomService(self.control,transport).reconcile(cid)
        updated=await self.control.get(cid)
        self.assertEqual(updated['state'],'closing');self.assertEqual(updated['cause'],'transport_timeout')

    async def test_capacity_refusal_is_terminal_without_conversation(self):
        identity=self.identity();row=await self.control.adopt_sip(identity,'AJ_'+uuid4().hex,0);cid=str(row['call_id']);self.ids.append(cid)
        self.assertEqual(row['state'],'closing');self.assertEqual(row['reservation_bytes'],0)
        self.assertIsNone(row['conversation_id']);self.assertIsNone(row['recording_id'])
        self.assertIsNone(await self.control.adopt_sip(identity,'AJ_retry',100*1024**3))
    async def test_sip_reconciler_never_recreates_native_room_or_dispatch(self):
        from anita.rooms.service import RoomService
        identity=self.identity();row=await self.control.adopt_sip(identity,'AJ_'+uuid4().hex,100*1024**3);cid=str(row['call_id']);self.ids.append(cid)
        transport=AsyncMock();transport.rooms.return_value=[SimpleNamespace(sid=identity.room_sid)]
        transport.participants.return_value=[]
        await RoomService(self.control,transport).reconcile(cid)
        transport.create.assert_not_called();transport.dispatch.assert_not_called();transport.start.assert_not_called()
        self.assertEqual((await self.control.get(cid))['cause'],'sip_participant_missing')

class SIPWireClient(unittest.TestCase):
    def exercise(self,status,challenge_header,authorization_header):
        from scripts.sip_client import call,parse
        class Socket:
            def __init__(self,port):self.port=port;self.queue=[];self.sent=[]
            def bind(self,_):pass
            def getsockname(self):return ('127.0.0.1',self.port)
            def close(self):pass
            def sendto(self,data,target):
                self.sent.append(data)
                if self.port!=15060:return
                line,headers,body=parse(data)
                if line.startswith('INVITE '):
                    authenticated=authorization_header.lower() in headers
                    response='SIP/2.0 200 OK' if authenticated else 'SIP/2.0 '+str(status)+' Authentication Required'
                    extra=('Contact: <sip:fixture@127.0.0.1:5060>\r\n' if authenticated else challenge_header+': Digest realm="fixture", nonce="secret-nonce"\r\n')
                    sdp='v=0\r\nc=IN IP4 127.0.0.1\r\nm=audio 12000 RTP/AVP 0\r\n' if authenticated else ''
                    response+='\r\n'+''.join(k.title()+': '+headers[k]+'\r\n' for k in ('via','from','to','call-id','cseq'))+extra+'Content-Length: '+str(len(sdp))+'\r\n\r\n'+sdp
                    self.queue.append(response.encode())
                if line.startswith('BYE '):
                    self.queue.append(('SIP/2.0 200 OK\r\nCall-ID: '+headers['call-id']+'\r\nCSeq: '+headers['cseq']+'\r\n\r\n').encode())
            def recvfrom(self,_):return self.queue.pop(0),('127.0.0.1',5060)
        sip=Socket(15060);rtp=Socket(15061)
        def ready(read,*_):return ([s for s in read if s.queue],[],[])
        with patch('scripts.sip_client.socket.socket',side_effect=[sip,rtp]),patch('scripts.sip_client.select.select',side_effect=ready):
            result=call({'did':'+15555550100','username':'fixture','password':'private'},duration=.02,wait=0)
        self.assertTrue(result['invite']);self.assertTrue(result['digest']);self.assertTrue(result['bye_confirmed'])
        requests=[parse(x) for x in sip.sent]
        self.assertEqual([x[0].split()[0] for x in requests],['INVITE','ACK','INVITE','ACK','BYE'])
        self.assertEqual(requests[0][1]['via'],requests[1][1]['via'])
        self.assertIn(authorization_header.lower(),requests[2][1]);self.assertNotIn('private',json.dumps(requests))
        self.assertEqual(requests[2][1]['cseq'],'2 INVITE')
    def test_proxy_digest_407_and_transaction_ack(self):self.exercise(407,'Proxy-Authenticate','Proxy-Authorization')
    def test_digest_401_and_transaction_ack(self):self.exercise(401,'WWW-Authenticate','Authorization')

class SIPLogPrivacy(unittest.TestCase):
    def test_structured_job_exception_and_format_arguments_do_not_export_numbers(self):
        import logging
        from anita.rooms.logging import SIPLogFilter
        raw='+15555550199'
        record=logging.LogRecord('livekit.agents',logging.ERROR,__file__,1,'failed job %s',({'room':raw},),None)
        record.room_name='room-'+raw;record.participant_identity=raw;record.job={'room':raw};record.url='ws://host/rtc?access_token=secret'
        try:raise ValueError('SDP '+raw+' secret')
        except ValueError:
            import sys
            record.exc_info=sys.exc_info()
        with patch.dict(os.environ,{'ANITA_SIP_ENABLED':'true'}):self.assertTrue(SIPLogFilter().filter(record))
        formatted=logging.Formatter('%(levelname)s %(message)s').format(record)
        self.assertNotIn(raw,formatted+repr(record.__dict__));self.assertNotIn('access_token',repr(record.__dict__))
        self.assertIn('ValueError',formatted);self.assertIn('ERROR',formatted)
