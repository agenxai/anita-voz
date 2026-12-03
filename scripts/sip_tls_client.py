"""Native synthetic TLS/SDES-SRTP probe, independent of Docker/LiveKit RTC.

Only the reviewed fictitious-DID manifest for sip.agenxai.co:5061 is accepted.
No carrier APIs, microphone, production dependencies or homemade SRTP crypto.
Optional --audio-output stores authenticated inbound PCMU payloads0600 (raw .ulaw).
NAT/firewall forwarding remains an operator prerequisite; advertise-ip alone
cannot open a router. Negative statuses are observations, not universal proof of
cause: compare with a successful encrypted call using unchanged credentials/ACL.
"""
import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import ssl
import struct
import time

from anita.recordings.store import atomic_json
from scripts.probar_sip_seguro import manifest
from scripts.sip_client import parse,digest,frames

MAX_HEADER=16384
MAX_BODY=32768
NEGATIVE_STATUSES=frozenset((415,488,606))


def checked_manifest(path):
    config=manifest(path)
    if config['host']!='sip.agenxai.co':raise ValueError('tls_fixture_fixed_destination_required')
    for key in ('username','password'):
        if not isinstance(config[key],str) or len(config[key])>256 or any(c in config[key] for c in '\r\n"\\'):
            raise ValueError('tls_fixture_credentials_invalid')
    return config


def public_ipv4(value):
    try:address=ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:raise ValueError('tls_fixture_global_ipv4_required') from None
    if not address.is_global:raise ValueError('tls_fixture_global_ipv4_required')
    return str(address)


class Framing:
    """Incremental bounded SIP-over-TCP framing; body length is bytes."""
    def __init__(self):self.buffer=b''
    def feed(self,data):
        self.buffer+=data
        if len(self.buffer)>MAX_HEADER+MAX_BODY:raise ValueError('tls_fixture_frame_too_large')
    def pop(self):
        # RFC5626 keepalive CRLF may precede the next SIP message.
        while self.buffer.startswith(b'\r\n'):self.buffer=self.buffer[2:]
        marker=self.buffer.find(b'\r\n\r\n')
        if marker<0:
            if len(self.buffer)>MAX_HEADER:raise ValueError('tls_fixture_header_too_large')
            return None
        if marker>MAX_HEADER:raise ValueError('tls_fixture_header_too_large')
        try:headers=self.buffer[:marker].decode('ascii').split('\r\n')
        except UnicodeError:raise ValueError('tls_fixture_header_encoding') from None
        lengths=[line.partition(':')[2].strip() for line in headers[1:] if line.partition(':')[0].lower() in ('content-length','l')]
        if len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,6}',lengths[0]):raise ValueError('tls_fixture_content_length_required')
        length=int(lengths[0])
        if length>MAX_BODY:raise ValueError('tls_fixture_body_too_large')
        end=marker+4+length
        if len(self.buffer)<end:return None
        frame=self.buffer[:end];self.buffer=self.buffer[end:]
        return parse(frame)


class Reader:
    def __init__(self,connection):self.connection=connection;self.framing=Framing()
    def next(self,timeout):
        deadline=time.monotonic()+timeout
        while True:
            message=self.framing.pop()
            if message:return message
            remaining=deadline-time.monotonic()
            if remaining<=0:return None
            if not self.connection.pending() and not select.select([self.connection],[],[],remaining)[0]:return None
            data=self.connection.recv(4096)
            if not data:raise ValueError('tls_fixture_connection_closed')
            self.framing.feed(data)


def crypto_session(key,*,inbound):
    # Optional probe-only dependency, imported only when SRTP is requested.
    try:from pylibsrtp import Policy,Session
    except ImportError:raise ValueError('tls_fixture_optional_pylibsrtp_required') from None
    return Session(Policy(key=key,ssrc_type=Policy.SSRC_ANY_INBOUND if inbound else Policy.SSRC_ANY_OUTBOUND,
        srtp_profile=Policy.SRTP_PROFILE_AES128_CM_SHA1_80))


def offer(ip,port,key=None):
    lines=['v=0',f'o=fixture 1 1 IN IP4 {ip}','s=Synthetic private fixture',f'c=IN IP4 {ip}',
        't=0 0',f'm=audio {port} '+('RTP/SAVP' if key else 'RTP/AVP')+' 0','a=rtpmap:0 PCMU/8000','a=sendrecv']
    if key:lines.append('a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:'+base64.b64encode(key).decode())
    return '\r\n'.join(lines)+'\r\n'


def answer(body,peer_ip):
    lines=body.splitlines();media=[x for x in lines if x.startswith('m=')]
    if len(media)!=1:raise ValueError('tls_fixture_answer_media_invalid')
    parts=media[0].split()
    if len(parts)<4 or parts[0]!='m=audio' or parts[2]!='RTP/SAVP' or '0' not in parts[3:]:raise ValueError('tls_fixture_answer_srtp_pcmu_required')
    try:port=int(parts[1])
    except ValueError:raise ValueError('tls_fixture_answer_port_invalid') from None
    if not 1<=port<=65535:raise ValueError('tls_fixture_answer_port_invalid')
    addresses=[x.removeprefix('c=IN IP4 ') for x in lines if x.startswith('c=IN IP4 ')]
    if not addresses or any(x!=peer_ip for x in addresses):raise ValueError('tls_fixture_answer_destination_mismatch')
    keys=[x for x in lines if x.startswith('a=crypto:')]
    if len(keys)!=1:raise ValueError('tls_fixture_answer_crypto_required')
    match=re.fullmatch(r'a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)',keys[0])
    if not match:raise ValueError('tls_fixture_answer_crypto_unsupported')
    try:key=base64.b64decode(match[1],validate=True)
    except ValueError:raise ValueError('tls_fixture_answer_crypto_invalid') from None
    if len(key)!=30:raise ValueError('tls_fixture_answer_crypto_invalid')
    return (peer_ip,port),key


def pcmu_payload(packet):
    if len(packet)<12 or packet[0]>>6!=2 or packet[1]&127!=0:return None
    offset=12+4*(packet[0]&15)
    if packet[0]&16:
        if len(packet)<offset+4:return None
        offset+=4+4*struct.unpack('!H',packet[offset+2:offset+4])[0]
    end=len(packet)
    if packet[0]&32:
        padding=packet[-1]
        if not padding or padding>end-offset:return None
        end-=padding
    return packet[offset:end] if offset<end else None


def status_code(line):
    match=re.fullmatch(r'SIP/2.0 ([1-6][0-9]{2}) [^\r\n]*',line)
    if not match:raise ValueError('tls_fixture_response_invalid')
    return int(match[1])


def call(config,advertise_ip,*,seconds=30,without_srtp=False,stop_file=None,ready_file=None,audio_output=None):
    advertise_ip=public_ipv4(advertise_ip)
    if not 1<=seconds<=180:raise ValueError('tls_fixture_duration_invalid')
    context=ssl.create_default_context();context.minimum_version=ssl.TLSVersion.TLSv1_2
    udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('0.0.0.0',0))
    connection=None;sink=None;dialog_established=False;key=None if without_srtp else secrets.token_bytes(30)
    report={'passed':False,'tls_verified':False,'srtp_authenticated_packets':0,'srtp_authentication_failures':0,
        'nonzero_pcmu_packets':0,'rtp_sent':0,'bye_confirmed':False,'mode':'plain_negative' if without_srtp else 'srtp'}
    try:
        outbound=crypto_session(key,inbound=False) if key else None
        connection=context.wrap_socket(socket.create_connection((config['host'],5061),timeout=5),server_hostname=config['host'])
        connection.settimeout(5);reader=Reader(connection);peer_ip=connection.getpeername()[0]
        report['tls_verified']=True;report['tls_version']=connection.version();report['digest_authenticated']=False
        uri='sip:'+config['did']+'@'+config['host']+':5061;transport=tls';remote_uri=uri
        callid=secrets.token_hex(16)+'@fixture.invalid';tag=secrets.token_hex(8);to='<'+uri+'>'
        cseq=1;branch=None;auth=None;auth_header='Authorization';challenges=0
        def send(method,body='',*,transaction_ack=False,reply=None):
            nonlocal branch
            selected=branch if transaction_ack else 'z9hG4bK'+secrets.token_hex(12)
            if method=='INVITE':branch=selected
            if reply:
                headers=[reply]+[k.title()+': '+body[k] for k in ('via','from','to','call-id','cseq')];body=''
            else:
                headers=[method+' '+(remote_uri if method=='BYE' else uri)+' SIP/2.0',
                    f'Via: SIP/2.0/TLS {advertise_ip}:{connection.getsockname()[1]};branch={selected};rport;alias',
                    'Max-Forwards: 20',f'From: <sip:fixture@fixture.invalid>;tag={tag}','To: '+to,
                    'Call-ID: '+callid,f'CSeq: {cseq} {method}',
                    f'Contact: <sip:fixture@{advertise_ip}:{connection.getsockname()[1]};transport=tls>']
                if method=='INVITE' and auth:headers.append(auth_header+': '+auth)
                if body:headers.append('Content-Type: application/sdp')
            connection.sendall(('\r\n'.join(headers)+'\r\nContent-Length: '+str(len(body.encode()))+'\r\n\r\n'+body).encode())
        sdp=offer(advertise_ip,udp.getsockname()[1],key);send('INVITE',sdp);deadline=time.monotonic()+40
        while True:
            if time.monotonic()>=deadline:raise ValueError('tls_fixture_invite_timeout_inconclusive')
            message=reader.next(min(1,deadline-time.monotonic()))
            if not message:continue
            line,headers,body=message
            if headers.get('call-id')!=callid:continue
            code=status_code(line)
            if headers.get('cseq')!=str(cseq)+' INVITE':continue
            if code<200:continue
            to=headers.get('to',to)
            if code in (401,407):
                send('ACK',transaction_ack=True);challenges+=1
                if challenges>2:raise ValueError('tls_fixture_authentication_inconclusive')
                auth_header='Proxy-Authorization' if code==407 else 'Authorization'
                challenge=headers.get('proxy-authenticate' if code==407 else 'www-authenticate','')
                auth=digest(challenge,config['username'],config['password'],uri)
                cseq+=1;to='<'+uri+'>';send('INVITE',sdp);continue
            if code>=300:
                send('ACK',transaction_ack=True);report['sip_status']=code;report['digest_authenticated']=challenges>0
                report['passed']=without_srtp and challenges>0 and code in NEGATIVE_STATUSES
                if not report['passed']:raise ValueError('tls_fixture_rejection_inconclusive')
                return report
            remote_uri=headers.get('contact','<'+uri+'>').strip('<>')
            if '\r' in remote_uri or '\n' in remote_uri or not remote_uri.startswith(('sip:','sips:')):raise ValueError('tls_fixture_contact_invalid')
            send('ACK');dialog_established=True;report['digest_authenticated']=challenges>0
            if without_srtp:
                raise ValueError('tls_fixture_plain_media_accepted')
            destination,remote_key=answer(body,peer_ip);inbound=crypto_session(remote_key,inbound=True)
            break
        if ready_file:atomic_json(Path(ready_file),{'ready':True,'tls_verified':True,'srtp_negotiated':True})
        packet=frames(seconds=.02)[0];sequence=secrets.randbelow(65536);ssrc=secrets.randbits(32)
        if audio_output:sink=os.fdopen(os.open(audio_output,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),'wb')
        started=time.monotonic();deadline=started+seconds;next_send=started;remote_bye=False
        while time.monotonic()<deadline and not (stop_file and Path(stop_file).exists()):
            now=time.monotonic()
            if now>=next_send:
                index=report['rtp_sent'];rtp=struct.pack('!BBHII',0x80,0,(sequence+index)&65535,index*160,ssrc)+packet
                udp.sendto(outbound.protect(rtp),destination);report['rtp_sent']+=1;next_send+=.02
            if select.select([udp],[],[],0)[0]:
                data,address=udp.recvfrom(4096)
                if address[0]==peer_ip:
                    try:plain=inbound.unprotect(data)
                    except Exception:report['srtp_authentication_failures']+=1
                    else:
                        payload=pcmu_payload(plain)
                        if payload:
                            report['srtp_authenticated_packets']+=1
                            if any(x not in (0xff,0x7f) for x in payload):report['nonzero_pcmu_packets']+=1
                            if sink:sink.write(payload)
            message=reader.next(.005)
            if message:
                line,headers,body=message
                if headers.get('call-id')==callid and line.startswith('BYE '):
                    send('',headers,reply='SIP/2.0 200 OK');report['bye_confirmed']=True;remote_bye=True;break
        if not remote_bye:
            cseq+=1;send('BYE');deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                message=reader.next(.2)
                if not message:continue
                line,headers,_=message
                if headers.get('call-id')==callid and headers.get('cseq')==str(cseq)+' BYE' and status_code(line)==200:
                    report['bye_confirmed']=True;break
        report['duration_seconds']=round(time.monotonic()-started,3)
        report['passed']=report['digest_authenticated'] and report['bye_confirmed'] and report['srtp_authenticated_packets']>0 and report['nonzero_pcmu_packets']>0
        return report
    finally:
        if dialog_established and not report['bye_confirmed']:
            # An accepted dialog survives a local SDP/file/decoder failure.
            # Best effort only: cleanup cannot replace the original exception.
            try:
                connection.settimeout(.5);cseq+=1;send('BYE')
                cleanup_deadline=time.monotonic()+2
                while time.monotonic()<cleanup_deadline:
                    message=reader.next(min(.2,cleanup_deadline-time.monotonic()))
                    if not message:continue
                    line,headers,_=message
                    if headers.get('call-id')!=callid:continue
                    if line.startswith('BYE '):
                        send('',headers,reply='SIP/2.0 200 OK');report['bye_confirmed']=True;break
                    if headers.get('cseq')==str(cseq)+' BYE' and status_code(line)==200:
                        report['bye_confirmed']=True;break
            except Exception:pass
        if sink:sink.close()
        udp.close()
        if connection:connection.close()


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True);parser.add_argument('--advertise-ip',required=True)
    parser.add_argument('--seconds',type=float,default=30);parser.add_argument('--without-srtp',action='store_true')
    parser.add_argument('--stop-file',type=Path);parser.add_argument('--ready-file',type=Path)
    parser.add_argument('--audio-output',type=Path);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    try:
        result=call(checked_manifest(args.manifest),args.advertise_ip,seconds=args.seconds,without_srtp=args.without_srtp,
            stop_file=args.stop_file,ready_file=args.ready_file,audio_output=args.audio_output)
        atomic_json(args.report,result);print(json.dumps(result))
        if not result['passed']:parser.exit(1,'tls_fixture_media_incomplete\n')
    except Exception as error:
        code=str(error) if re.fullmatch(r'tls_fixture_[a-z_]{1,90}',str(error)) else 'tls_fixture_failed_private_diagnostics_required'
        atomic_json(args.report,{'passed':False,'error':code});parser.exit(1,code+'\n')

if __name__=='__main__':main()
