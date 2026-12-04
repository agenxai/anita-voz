"""Private loopback-only SIP/Digest + PCMU RTP fixture, stdlib only.

No microphone, carrier, contact lookup or account APIs. Run in Server's network
namespace on Docker Desktop. Raw audio stays in the private output directory.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import socket
import struct
import time
import wave


def parse(data):
    text=data.decode('utf-8',errors='strict');head,_,body=text.partition('\r\n\r\n')
    lines=head.split('\r\n');headers={}
    for line in lines[1:]:
        key,sep,value=line.partition(':')
        if sep:headers[key.lower()]=value.strip()
    return lines[0],headers,body


def ulaw(sample):
    # G.711 mu-law, zero maps to 0xff. Clipped PCM16 input.
    sign=0x80 if sample<0 else 0
    value=min(32635,abs(sample))+132
    exponent=max(0,min(7,value.bit_length()-8))
    mantissa=(value>>(exponent+3))&15
    return (~(sign|(exponent<<4)|mantissa))&255


def frames(path=None,seconds=2,hz=440):
    if path:
        with wave.open(str(path),'rb') as audio:
            if audio.getsampwidth()!=2 or audio.getnchannels() not in (1,2):raise ValueError('fixture_pcm16_required')
            rate=audio.getframerate();channels=audio.getnchannels();raw=audio.readframes(audio.getnframes())
            samples=struct.unpack('<'+'h'*(len(raw)//2),raw)
            data=[samples[int(i*rate/8000)*channels] for i in range(int(len(samples)/channels*8000/rate))]
    else:data=[int(6000*math.sin(2*math.pi*hz*i/8000)) for i in range(int(seconds*8000))]
    if len(data)>90*8000:raise ValueError('fixture_audio_too_long')
    encoded=bytes(map(ulaw,data))
    return [encoded[i:i+160].ljust(160,b'\xff') for i in range(0,len(encoded),160)]


def digest(challenge,username,password,uri):
    fields={}
    for match in re.finditer(r'(\w+)=(?:"([^"]*)"|([^,\s]+))',challenge):
        fields[match[1]]=match[2] if match[2] is not None else match[3]
    if fields.get('algorithm','MD5').upper()!='MD5':raise ValueError('fixture_digest_algorithm')
    nonce=fields['nonce'];realm=fields['realm'];cnonce=secrets.token_hex(8)
    md5=lambda x:hashlib.md5(x.encode()).hexdigest()
    ha1=md5(username+':'+realm+':'+password);ha2=md5('INVITE:'+uri)
    qop='auth' if 'auth' in fields.get('qop','').split(',') else None
    response=md5(ha1+':'+nonce+(':'+ '00000001:'+cnonce+':auth' if qop else '')+':'+ha2)
    result=f'Digest username="{username}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{response}", algorithm=MD5'
    if qop:result+=f', qop=auth, nc=00000001, cnonce="{cnonce}"'
    if fields.get('opaque'):result+=', opaque="'+fields['opaque']+'"'
    return result


def call(config,audio=None,*,duration=2,wait=5,lead_in=0,output=None,ready_file=None,stop_file=None,progress_file=None,tone_hz=440):
    sip=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);sip.bind(('127.0.0.1',0))
    rtp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);rtp.bind(('127.0.0.1',0))
    uri='sip:'+config['did']+'@127.0.0.1:5060';callid=config.get('call_id',secrets.token_hex(16)+'@fixture.invalid')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}@fixture\.invalid',callid):raise ValueError('fixture_call_id_invalid')
    tag=secrets.token_hex(8)
    local=sip.getsockname()[1];to='<'+uri+'>';cseq=1;authorization=None;authorization_header='Authorization';received=0;bye=False;challenge_count=0;invite_branch=None
    target=('127.0.0.1',5060);remote_rtp=None;remote_uri=uri
    def send(method,body='',*,auth=None,sequence=None,transaction_ack=False):
        nonlocal invite_branch
        branch=invite_branch if transaction_ack else 'z9hG4bK'+secrets.token_hex(10)
        if method=='INVITE':invite_branch=branch
        sequence=cseq if sequence is None else sequence
        headers=[method+' '+(remote_uri if method=='BYE' else uri)+' SIP/2.0',
            f'Via: SIP/2.0/UDP 127.0.0.1:{local};branch='+branch,
            'Max-Forwards: 20',f'From: <sip:fixture@fixture.invalid>;tag={tag}',
            'To: '+to,'Call-ID: '+callid,f'CSeq: {sequence} {method}',f'Contact: <sip:fixture@127.0.0.1:{local}>']
        if auth:headers.append(authorization_header+': '+auth)
        if body:headers.append('Content-Type: application/sdp')
        headers.append('Content-Length: '+str(len(body.encode())))
        sip.sendto(('\r\n'.join(headers)+'\r\n\r\n'+body).encode(),target)
    def report_file(path,value):
        if not path:return
        path=Path(path);temporary=path.with_name('.'+path.name+'.tmp')
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as file:
            json.dump(value,file);file.flush();os.fsync(file.fileno())
        os.replace(temporary,path)
    sdp=f'v=0\r\no=fixture 1 1 IN IP4 127.0.0.1\r\ns=Private fixture\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio {rtp.getsockname()[1]} RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\na=sendrecv\r\n'
    try:
        send('INVITE',sdp);deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if not select.select([sip],[],[],.2)[0]:continue
            data,address=sip.recvfrom(65536);status,headers,body=parse(data)
            if headers.get('call-id')!=callid:continue
            if status.startswith(('SIP/2.0 401','SIP/2.0 407')):
                challenge_count+=1
                if challenge_count>2:raise ValueError('fixture_authentication_rejected')
                to=headers['to'];send('ACK',transaction_ack=True);to='<'+uri+'>';cseq+=1
                proxy=status.startswith('SIP/2.0 407')
                authorization_header='Proxy-Authorization' if proxy else 'Authorization'
                authorization=digest(headers['proxy-authenticate' if proxy else 'www-authenticate'],config['username'],config['password'],uri)
                send('INVITE',sdp,auth=authorization)
            elif status.startswith('SIP/2.0 200') and headers.get('cseq','').endswith('INVITE'):
                to=headers['to'];remote_uri=headers.get('contact','<'+uri+'>').strip('<>')
                send('ACK');match=re.search(r'm=audio (\d+)',body);ip=re.search(r'c=IN IP4 ([0-9.]+)',body)
                if not match or not ip or ip[1]!='127.0.0.1':raise ValueError('fixture_nonloopback_sdp')
                remote_rtp=(ip[1],int(match[1]));break
            elif re.match(r'SIP/2.0 [4-6]',status):
                to=headers['to'];send('ACK',transaction_ack=True)
                raise ValueError('fixture_invite_rejected_'+status.split(' ')[1])
        if not remote_rtp:raise TimeoutError('fixture_invite_timeout')
        report_file(ready_file,{'invite':True,'digest':bool(authorization),'sip_call_id':callid})
        packets=[b'\xff'*160]*int(lead_in*50)+frames(audio,duration,tone_hz)+[b'\xff'*160]*int(wait*50);started=time.monotonic();index=0;seq=0;ssrc=secrets.randbits(32)
        audio_end=started+len(packets)*.02;deadline=audio_end
        sink=os.fdopen(os.open(output,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600),'wb') if output else None
        next_progress=0
        try:
            while time.monotonic()<deadline:
                now=time.monotonic()
                if stop_file and Path(stop_file).exists():break
                if progress_file and now>=next_progress:
                    report_file(progress_file,{'state':'media','rtp_sent':index,'rtp_received':received})
                    next_progress=now+.25
                if index<len(packets) and now>=started+index*.02:
                    rtp.sendto(struct.pack('!BBHII',0x80,0,seq,index*160,ssrc)+packets[index],remote_rtp)
                    index+=1;seq=(seq+1)&65535
                for sock in select.select([sip,rtp],[],[],.005)[0]:
                    data,address=sock.recvfrom(65536)
                    if sock is rtp:
                        if len(data)>=12 and data[0]>>6==2 and data[1]&127==0:
                            received+=1
                            if sink:sink.write(data[12:])
                    else:
                        status,headers,body=parse(data)
                        if status.startswith('BYE ') and headers.get('call-id')==callid:
                            response=['SIP/2.0 200 OK']+[k.title()+': '+headers[k] for k in ('via','from','to','call-id','cseq')]+['Content-Length: 0']
                            sip.sendto(('\r\n'.join(response)+'\r\n\r\n').encode(),address);bye=True;break
                if bye:break
        finally:
            if sink:sink.close()
        if not bye:
            cseq+=1;send('BYE');deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                if not select.select([sip],[],[],.2)[0]:continue
                status,headers,_=parse(sip.recvfrom(65536)[0])
                if status.startswith('SIP/2.0 200') and headers.get('cseq','').endswith('BYE'):bye=True;break
        result={'invite':True,'digest':bool(authorization),'rtp_sent':index,'rtp_received':received,'bye_confirmed':bye}
        report_file(progress_file,dict(result,state='closed'))
        return result
    finally:sip.close();rtp.close()


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--ready-file',type=Path);parser.add_argument('--stop-file',type=Path);parser.add_argument('--progress-file',type=Path)
    parser.add_argument('--tone-hz',type=int,default=440);parser.add_argument('--audio',type=Path);parser.add_argument('--seconds',type=float,default=2)
    parser.add_argument('--lead-in',type=float,default=0);parser.add_argument('--wait',type=float,default=5);parser.add_argument('--output',type=Path);args=parser.parse_args()
    if not 0<args.seconds<=90 or not 0<=args.wait<=90 or not 0<=args.lead_in<=60 or not 100<=args.tone_hz<=3000:raise ValueError('fixture_duration_invalid')
    result=call(json.loads(args.config.read_text()),args.audio,duration=args.seconds,wait=args.wait,lead_in=args.lead_in,output=args.output,ready_file=args.ready_file,stop_file=args.stop_file,progress_file=args.progress_file,tone_hz=args.tone_hz)
    print(json.dumps(result))
    if not result['bye_confirmed'] or not result['rtp_received']:raise SystemExit(1)

if __name__=='__main__':main()
