"""Native TLS fixture offline contracts. No socket is opened."""
import base64
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock,patch
from scripts.sip_tls_client import Framing,offer,answer,pcmu_payload,public_ipv4,checked_manifest,crypto_session,call
from scripts.sip_local import DID


class TLSContracts(unittest.TestCase):
    def test_fragmented_and_pipelined_frames_with_byte_length(self):
        frame=b'SIP/2.0 200 OK\r\nContent-Length: 3\r\n\r\nabc'
        framing=Framing();framing.feed(frame[:22]);self.assertIsNone(framing.pop())
        framing.feed(frame[22:]+frame);self.assertEqual(framing.pop()[2],'abc');self.assertEqual(framing.pop()[2],'abc');self.assertIsNone(framing.pop())
    def test_invalid_and_unbounded_lengths_rejected(self):
        for headers in ('','Content-Length: -1\r\n','Content-Length: 40000\r\n','Content-Length: 0\r\nContent-Length: 0\r\n'):
            framing=Framing();framing.feed(('SIP/2.0 200 OK\r\n'+headers+'\r\n').encode())
            with self.assertRaises(ValueError):framing.pop()
        with self.assertRaises(ValueError):Framing().feed(b'x'*50000)
    def test_sdes_contract_and_fixed_peer(self):
        key=b'a'*30;sdp=offer('31.97.14.13',12000,key)
        destination,parsed=answer(sdp,'31.97.14.13');self.assertEqual(destination,('31.97.14.13',12000));self.assertEqual(parsed,key)
        for invalid in (sdp.replace('RTP/SAVP','RTP/AVP'),sdp.replace('AES_CM_128_HMAC_SHA1_80','FAKE'),sdp.replace(base64.b64encode(key).decode(),'YWJj')):
            with self.assertRaises(ValueError):answer(invalid,'31.97.14.13')
        with self.assertRaises(ValueError):answer(sdp,'8.8.8.8')
        self.assertNotIn('crypto',offer('31.97.14.13',12000))
    def test_schema_and_advertise_ip_restrict_targets(self):
        config={'host':'sip.agenxai.co','port':5061,'did':DID,'username':'fixture','password':'fixture-secret-xyz',
            'remote_fixture_crm':'memory','no_pstn_route':True,'source_acl_reviewed':True,'fixture_namespace':'own'}
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'manifest.json';path.write_text(json.dumps(config));path.chmod(0o600)
            self.assertEqual(checked_manifest(path)['did'],DID)
            for changed in ({'host':'other.example.com'},{'did':'+15555550101'},{'password':'bad\r\nheader'},{'no_pstn_route':False}):
                path.write_text(json.dumps(dict(config,**changed)))
                with self.assertRaises(ValueError):checked_manifest(path)
        for ip in ('127.0.0.1','192.168.1.2','::1','bad'):
            with self.assertRaises(ValueError):public_ipv4(ip)
    def test_rtp_payload_extensions_and_padding(self):
        packet=struct.pack('!BBHII',0x80,0,1,1,1)+b'\xff'*160
        self.assertEqual(pcmu_payload(packet),b'\xff'*160)
        self.assertIsNone(pcmu_payload(b'short'))

    def test_digest_407_ack_cseq_and_explicit_negative(self):
        for status,success in ((415,True),(488,True),(606,True),(403,False),(408,False)):
            with self.subTest(status=status):
                connection=MagicMock();connection.getpeername.return_value=('31.97.14.13',5061);connection.getsockname.return_value=('10.0.0.1',4567)
                context=MagicMock();context.wrap_socket.return_value=connection
                udp=MagicMock();udp.getsockname.return_value=('0.0.0.0',12000)
                callid='a'*32+'@fixture.invalid'
                messages=[('SIP/2.0 407 Proxy Authentication Required',{'call-id':callid,'cseq':'1 INVITE','to':'<sip:fixture>;tag=remote',
                    'proxy-authenticate':'Digest realm="fixture", nonce="nonce"'},''),
                    ('SIP/2.0 '+str(status)+' Rejected',{'call-id':callid,'cseq':'2 INVITE','to':'<sip:fixture>;tag=remote'},'')]
                reader=MagicMock();reader.next.side_effect=messages
                config={'host':'sip.agenxai.co','did':DID,'username':'fixture','password':'fixture-secret-xyz'}
                with patch('scripts.sip_tls_client.socket.socket',return_value=udp),patch('scripts.sip_tls_client.socket.create_connection'),patch('scripts.sip_tls_client.ssl.create_default_context',return_value=context),patch('scripts.sip_tls_client.Reader',return_value=reader),patch('scripts.sip_tls_client.secrets.token_hex',return_value='a'*32):
                    if success:self.assertTrue(call(config,'8.8.8.8',without_srtp=True)['passed'])
                    else:
                        with self.assertRaisesRegex(ValueError,'inconclusive'):call(config,'8.8.8.8',without_srtp=True)
                requests=[entry.args[0].decode() for entry in connection.sendall.call_args_list]
                self.assertEqual([message.split()[0] for message in requests],['INVITE','ACK','INVITE','ACK'])
                self.assertIn('CSeq: 2 INVITE',requests[2]);self.assertIn('Proxy-Authorization:',requests[2]);self.assertNotIn('fixture-secret-xyz',requests[2])
                self.assertEqual(requests[0].split('Via: ')[1].split('\r\n')[0],requests[1].split('Via: ')[1].split('\r\n')[0])

    def test_authenticated_pcmu_and_remote_bye_use_existing_tls_connection(self):
        connection=MagicMock();connection.getpeername.return_value=('31.97.14.13',5061);connection.getsockname.return_value=('10.0.0.1',4567)
        context=MagicMock();context.wrap_socket.return_value=connection
        udp=MagicMock();udp.getsockname.return_value=('0.0.0.0',12000);udp.recvfrom.return_value=(b'protected',('31.97.14.13',12000))
        outbound=MagicMock();outbound.protect.return_value=b'encrypted'
        inbound=MagicMock();inbound.unprotect.return_value=struct.pack('!BBHII',0x80,0,1,160,123)+b'\x00'*160
        callid='a'*32+'@fixture.invalid'
        bye={'call-id':callid,'cseq':'88 BYE','via':'SIP/2.0/TLS peer;branch=remote','from':'<sip:remote>;tag=remote','to':'<sip:fixture>;tag=fixture'}
        messages=[('SIP/2.0 401 Unauthorized',{'call-id':callid,'cseq':'1 INVITE','to':'<sip:fixture>;tag=remote',
            'www-authenticate':'Digest realm="fixture", nonce="nonce"'},''),
            ('SIP/2.0 200 OK',{'call-id':callid,'cseq':'2 INVITE','to':'<sip:fixture>;tag=remote'},offer('31.97.14.13',12000,b'b'*30)),
            ('BYE sip:fixture SIP/2.0',bye,'')]
        reader=MagicMock();reader.next.side_effect=messages
        with tempfile.TemporaryDirectory() as root:
            ready=Path(root)/'ready.json';audio=Path(root)/'audio.ulaw'
            with patch('scripts.sip_tls_client.socket.socket',return_value=udp),patch('scripts.sip_tls_client.socket.create_connection'),patch('scripts.sip_tls_client.ssl.create_default_context',return_value=context),patch('scripts.sip_tls_client.Reader',return_value=reader),patch('scripts.sip_tls_client.secrets.token_hex',return_value='a'*32),patch('scripts.sip_tls_client.crypto_session',side_effect=[outbound,inbound]),patch('scripts.sip_tls_client.select.select',return_value=([udp],[],[])):
                result=call({'host':'sip.agenxai.co','did':DID,'username':'fixture','password':'secret'},'8.8.8.8',ready_file=ready,audio_output=audio)
            self.assertTrue(result['passed']);self.assertTrue(result['bye_confirmed'])
            self.assertEqual(result['srtp_authenticated_packets'],1);self.assertEqual(result['nonzero_pcmu_packets'],1)
            self.assertTrue(json.loads(ready.read_text())['srtp_negotiated']);self.assertEqual(audio.stat().st_mode&0o777,0o600)
            self.assertEqual(audio.read_bytes(),b'\x00'*160)
            response=connection.sendall.call_args_list[-1].args[0]
            self.assertTrue(response.startswith(b'SIP/2.0 200 OK'));self.assertIn(b'cseq: 88 bye',response.lower())

    def test_post_ack_failure_sends_bounded_bye_without_masking_original(self):
        for cleanup_result in (('SIP/2.0 200 OK',{'call-id':'a'*32+'@fixture.invalid','cseq':'3 BYE'},''),RuntimeError('cleanup failed')):
            with self.subTest(cleanup=type(cleanup_result).__name__):
                connection=MagicMock();connection.getpeername.return_value=('31.97.14.13',5061);connection.getsockname.return_value=('10.0.0.1',4567)
                context=MagicMock();context.wrap_socket.return_value=connection
                udp=MagicMock();udp.getsockname.return_value=('0.0.0.0',12000)
                callid='a'*32+'@fixture.invalid'
                reader=MagicMock();reader.next.side_effect=[
                    ('SIP/2.0 407 Auth',{'call-id':callid,'cseq':'1 INVITE','proxy-authenticate':'Digest realm="fixture", nonce="nonce"'},''),
                    ('SIP/2.0 200 OK',{'call-id':callid,'cseq':'2 INVITE'},'invalid SDP'),cleanup_result]
                with patch('scripts.sip_tls_client.socket.socket',return_value=udp),patch('scripts.sip_tls_client.socket.create_connection'),patch('scripts.sip_tls_client.ssl.create_default_context',return_value=context),patch('scripts.sip_tls_client.Reader',return_value=reader),patch('scripts.sip_tls_client.secrets.token_hex',return_value='a'*32),patch('scripts.sip_tls_client.crypto_session'):
                    with self.assertRaisesRegex(ValueError,'answer_media_invalid'):
                        call({'host':'sip.agenxai.co','did':DID,'username':'fixture','password':'secret'},'8.8.8.8')
                requests=[entry.args[0].split()[0] for entry in connection.sendall.call_args_list]
                self.assertEqual(requests,[b'INVITE',b'ACK',b'INVITE',b'ACK',b'BYE'])
                connection.settimeout.assert_any_call(.5);connection.close.assert_called_once();udp.close.assert_called_once()


@unittest.skipUnless(importlib.util.find_spec('pylibsrtp'),'optional probe-only pylibsrtp absent')
class OptionalSRTP(unittest.TestCase):
    def test_library_roundtrip_and_tamper_rejection(self):
        key=b'a'*30;outbound=crypto_session(key,inbound=False);inbound=crypto_session(key,inbound=True)
        packet=struct.pack('!BBHII',0x80,0,1,160,123)+b'\xff'*160
        protected=outbound.protect(packet);self.assertEqual(inbound.unprotect(protected),packet)
        tampered=bytearray(outbound.protect(struct.pack('!BBHII',0x80,0,2,320,123)+b'\xff'*160));tampered[-1]^=1
        with self.assertRaises(Exception):inbound.unprotect(bytes(tampered))
