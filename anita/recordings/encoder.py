"""Terminable bounded PCM writer. No codec threads or unbounded Python queues."""
import hashlib
import json
import multiprocessing
import os
import select
import socket
import struct
import time
import wave

from .signals import start_child,child_signal_policy

import numpy as np

HEADER=struct.Struct('!B d I H')
RATE=16000
WAV_HEADER=44
MAX_PACKET=8192


def wav_header(file,length):
    file.seek(0)
    file.write(struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',36+length,b'WAVE',b'fmt ',16,1,2,RATE,RATE*4,4,16,b'data',length))
    file.flush()
    os.fsync(file.fileno())


def validate_pcm_header(header):
    if len(header)!=WAV_HEADER:
        raise ValueError('invalid_audio_header')
    values=struct.unpack('<4sI4s4sIHHIIHH4sI',header)
    # Only the two length words may be stale after an interrupted own writer.
    expected=(b'RIFF',b'WAVE',b'fmt ',16,1,2,RATE,RATE*4,4,16,b'data')
    if (values[0],*values[2:12])!=expected:
        raise ValueError('invalid_audio_header')


def inspect_wav(path, *, repair=False):
    flags=os.O_RDWR if repair else os.O_RDONLY
    fd=os.open(path,flags | os.O_NOFOLLOW)
    with os.fdopen(fd,'r+b' if repair else 'rb') as file:
        size=os.fstat(file.fileno()).st_size
        if size < 44 or size > 100*1024*1024+44:
            raise ValueError('invalid_audio_size')
        if os.fstat(file.fileno()).st_mode & 0o077:
            raise ValueError('audio_not_private')
        if repair:
            # Only this module's canonical PCM file can be repaired.
            initial=file.read(44)
            validate_pcm_header(initial)
            size -= (size-44)%4
            file.truncate(size)
            wav_header(file,size-44)
        file.seek(0)
        with wave.open(file,'rb') as audio:
            if (audio.getnchannels(),audio.getframerate(),audio.getsampwidth()) != (2,RATE,2):
                raise ValueError('invalid_audio_format')
            duration=audio.getnframes()/RATE
            if audio.getnframes()*4+44 != size:
                raise ValueError('truncated_audio')
            total=0
            while block:=audio.readframes(16384): total+=len(block)
            if total!=size-44: raise ValueError('truncated_audio')
        file.seek(0)
        digest=hashlib.sha256()
        while block:=file.read(65536): digest.update(block)
    return {'size':size,'sha256':digest.hexdigest(),'duration':duration}


def write_process(sock, path, t0, max_bytes, max_duration, parent_pid, delay=0.0):
    """All IO/resampling/validation in a process the caller can terminate and reap."""
    child_signal_policy()
    os.umask(0o077)
    end=0
    reason='none'
    try:
        fd=os.open(path,os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w+b',buffering=0) as file:
            wav_header(file,0)
            while True:
                if os.getppid()!=parent_pid:
                    reason='process_ended';break
                if not select.select([sock],[],[],0.25)[0]:
                    if os.getppid()!=parent_pid:
                        reason='process_ended';break
                    continue
                packet=sock.recv(MAX_PACKET)
                if packet==b'F': break
                if packet==b'X': reason='capture_stopped';break
                if len(packet)<HEADER.size:
                    reason='encoder_packet';break
                channel,stamp,rate,channels=HEADER.unpack(packet[:HEADER.size])
                if channel not in (0,1) or not 8000<=rate<=192000 or not 1<=channels<=2:
                    reason='encoder_packet';break
                pcm=np.frombuffer(packet[HEADER.size:],dtype='<i2').reshape(-1,channels).mean(axis=1)
                count=round(len(pcm)*RATE/rate)
                if not count: continue
                if rate!=RATE:
                    pcm=np.interp(np.arange(count)*rate/RATE,np.arange(len(pcm)),pcm)
                pcm=pcm.astype('<i2')
                start=round((stamp-t0)*RATE)
                if start<0:
                    pcm=pcm[-start:];start=0
                stop=start+len(pcm)
                if stop>round(max_duration*RATE): reason='duration_limit';break
                if stop*4+44>max_bytes: reason='size_limit';break
                if not len(pcm): continue
                file.seek(44+start*4)
                block=file.read(len(pcm)*4)
                stereo=np.zeros((len(pcm),2),dtype='<i2')
                if block:
                    existing=np.frombuffer(block,dtype='<i2').reshape(-1,2)
                    stereo[:len(existing)]=existing
                stereo[:,channel]=pcm
                file.seek(44+start*4)
                file.write(stereo.tobytes())
                end=max(end,stop)
                if delay: time.sleep(delay)
            file.truncate(44+end*4)
            wav_header(file,end*4)
        result=inspect_wav(path)
        result['cause']=reason
        sock.send(json.dumps(result).encode())
    except BaseException:
        try: sock.send(b'{"cause":"encoder_failed"}')
        except OSError: pass
    finally:
        sock.close()


class Encoder:
    def __init__(self,path,t0,*,max_bytes,max_duration,buffer_bytes=2*1024*1024,delay=0):
        self.sock,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
        for sock in (self.sock,child):
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,buffer_bytes)
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,buffer_bytes)
        self.sock.setblocking(False)
        self.process=multiprocessing.get_context('spawn').Process(target=write_process,
            args=(child,str(path),t0,max_bytes,max_duration,os.getpid(),delay),daemon=False)
        try:
            start_child(self.process)
        except BaseException:
            self.sock.close();child.close()
            if self.process.pid and self.process.is_alive():
                self.process.kill();self.process.join(timeout=1)
            raise
        child.close()
        self.closed=False
        self.cause='none'
        self.result=None

    def abort(self):
        """Synchronous startup cleanup, before any device/session is opened."""
        try:
            if self.process.is_alive(): self.process.kill()
            self.process.join(timeout=1)
        finally:
            self.sock.close();self.closed=True

    def poll(self):
        if self.result is None:
            try: self.result=json.loads(self.sock.recv(MAX_PACKET))
            except BlockingIOError: pass
            except (ValueError,OSError): self.cause='encoder_failed'
        return self.result

    def push(self,channel,stamp,frame):
        if self.closed or self.cause!='none': return False
        result=self.poll()
        if result:
            self.cause=result.get('cause','encoder_failed')
            if self.cause=='none': self.cause='encoder_ended'
            return False
        # Never accept arbitrarily large SDK frames or copy an unlimited segment.
        if frame.data.nbytes+HEADER.size>MAX_PACKET or frame.duration>.041 or not 8000<=frame.sample_rate<=192000 or not 1<=frame.num_channels<=2:
            self.cause='frame_limit';return False
        data=bytes(frame.data)
        packet=HEADER.pack(channel,stamp,frame.sample_rate,frame.num_channels)+data
        try: self.sock.send(packet)
        except (BlockingIOError,OSError): self.cause='queue_overflow';return False
        return True

    async def close(self, timeout=5):
        import asyncio
        deadline=time.monotonic()+timeout
        try:
            while not self.result and time.monotonic()<deadline:
                if not self.closed:
                    try:
                        self.sock.send(b'F' if self.cause=='none' else b'X');self.closed=True
                    except BlockingIOError: pass
                    except OSError: self.cause='encoder_failed';break
                self.poll()
                if self.result: break
                if not self.process.is_alive(): break
                await asyncio.sleep(0.01)
            if self.process.is_alive() and self.result:
                while self.process.is_alive() and time.monotonic()<deadline:
                    await asyncio.sleep(0.01)
            if self.process.is_alive():
                self.process.kill()
                self.cause='close_timeout'
            # A killed child is always reaped; no daemon encoder/thread survives.
            self.process.join(timeout=1)
            if self.process.is_alive(): raise RuntimeError('encoder_not_reaped')
            result=self.result or {'cause':self.cause if self.cause!='none' else 'encoder_failed'}
            if self.cause!='none': result['cause']=self.cause
            return result
        finally:
            if self.process.is_alive():
                self.process.kill();self.process.join(timeout=1)
            self.sock.close()
            self.closed=True
