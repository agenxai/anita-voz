"""Public LiveKit IO wrappers. Output is committed only when the sink reports playback."""
import asyncio
from collections import deque
from contextlib import ExitStack
import time
from uuid import uuid4

from livekit import rtc
from livekit.agents.voice import io

from .encoder import Encoder,MAX_PACKET,HEADER
from .store import Store, now


class RecordingInput(io.AudioInput):
    def __init__(self,source,recording):
        super().__init__(label='Anita bounded recording',source=source)
        self.recording=recording
        self.next_start=None
        self.last_end=None

    def on_attached(self):
        self.next_start=None
        super().on_attached()

    def on_detached(self):
        self.next_start=None
        super().on_detached()

    async def __anext__(self):
        frame=await self.source.__anext__()
        arrived=time.time()-frame.duration
        # A burst/backlog cannot overwrite samples already placed. Keep a sample
        # clock; re-anchor only forward after a real gap, or after detach/attach.
        stamp=arrived if self.next_start is None else self.next_start
        if self.last_end is not None: stamp=max(stamp,self.last_end)
        if arrived>stamp+.1: stamp=arrived
        self.next_start=stamp+frame.duration
        self.last_end=self.next_start
        self.recording.push(0,stamp,frame)
        return frame


class RecordingOutput(io.AudioOutput):
    """At most pending_bytes of generated audio; progress trims the consumed prefix."""
    def __init__(self,sink,recording,pending_bytes=2*1024*1024):
        super().__init__(label='Anita bounded recording',next_in_chain=sink,
            capabilities=io.AudioOutputCapabilities(pause=True),sample_rate=sink.sample_rate)
        self.recording=recording
        self.limit=pending_bytes
        self.frames=deque()
        self.bytes=0
        self.offset=0.0
        self.started_at=None
        self.progressed=False

    async def capture_frame(self,frame):
        # Save before await: progress can be reported synchronously inside sink.capture_frame.
        await super().capture_frame(frame)
        if self.recording.active:
            if self.bytes+frame.data.nbytes>self.limit:
                self.recording.fail('output_pending_limit')
                self.frames.clear();self.bytes=0
            else:
                data=bytes(frame.data)
                copy=rtc.AudioFrame(data,frame.sample_rate,frame.num_channels,frame.samples_per_channel)
                self.frames.append((self.offset,copy))
                self.bytes+=len(data)
        self.offset+=frame.duration
        await self.next_in_chain.capture_frame(frame)

    def on_playback_started(self,*,created_at):
        self.started_at=created_at
        super().on_playback_started(created_at=created_at)

    def place(self,started_at,offset,duration):
        until=offset+duration
        for pos,frame in tuple(self.frames):
            lo=max(offset,pos);hi=min(until,pos+frame.duration)
            if hi<=lo: continue
            rate=frame.sample_rate;channels=frame.num_channels
            self.recording.push(1,started_at+(lo-offset),frame,frame_offset=lo-pos,duration=hi-lo)
        while self.frames and self.frames[0][0]+self.frames[0][1].duration<=until+1e-5:
            _,frame=self.frames.popleft();self.bytes-=frame.data.nbytes

    def on_playback_progressed(self,*,started_at,offset,duration):
        self.progressed=True
        self.place(started_at,offset,duration)
        super().on_playback_progressed(started_at=started_at,offset=offset,duration=duration)

    def on_playback_finished(self,*,playback_position,interrupted,synchronized_transcript=None):
        if not self.progressed:
            self.place(self.started_at if self.started_at is not None else time.time()-playback_position,0,playback_position)
        if interrupted: self.recording.manifest.interruptions+=1
        self.frames.clear();self.bytes=0;self.offset=0.;self.started_at=None;self.progressed=False
        super().on_playback_finished(playback_position=playback_position,interrupted=interrupted,
            synchronized_transcript=synchronized_transcript)

    def flush(self):
        super().flush();self.next_in_chain.flush()

    def clear_buffer(self):
        self.next_in_chain.clear_buffer()


class RecordingCapture:
    def __init__(self,root,cid,trace_id,parent_span_id,*,source='console',max_duration=1800,
                 max_bytes=100*1024*1024,max_spool=1024**3,min_free=512*1024**2,
                 pending_bytes=2*1024**2,encoder_delay=0):
        if not 0<max_duration<=1800 or not 44<max_bytes<=100*1024**2 or max_spool<=0 or min_free<0 or not 0<pending_bytes<=2*1024**2:
            raise ValueError('invalid_recording_limits')
        self.store=Store(root)
        self.locks=ExitStack()
        self.encoder=None
        self.watchdog=None
        self.active=False
        self.closed=False
        self.on_limit=None
        self.output=None
        self.failure_saved=False
        self.max_duration=max_duration
        self.max_bytes=max_bytes
        self.pending_bytes=pending_bytes
        try:
            self.locks.enter_context(self.store.lock())
            remaining=self.store.check_capacity(max_spool,min_free)
            self.max_bytes=min(max_bytes,remaining)
            if self.max_bytes<65536: raise ValueError('spool_full')
            self.manifest=self.store.create(cid,trace_id,parent_span_id,source=source)
            self.locks.enter_context(self.store.lock(self.manifest.recording_id))
            self.t0=time.time()
            self.encoder=Encoder(self.store.path(self.manifest.recording_id,'audio.wav'),self.t0,
                max_bytes=self.max_bytes,max_duration=max_duration,delay=encoder_delay)
            self.manifest.encoder_pid=self.encoder.process.pid
            self.store.save(self.manifest)
            self.active=True
        except BaseException:
            try:
                if self.encoder: self.encoder.abort()
            finally: self.locks.close()
            raise

    @property
    def reference(self):
        return {**self.manifest.identity,'source':self.manifest.source,'capture':'recording'}

    def attach(self,session,on_limit=None):
        if session.input.audio is None or session.output.audio is None:
            raise ValueError('recording_io_missing')
        self.output=RecordingOutput(session.output.audio,self,self.pending_bytes)
        session.input.audio=RecordingInput(session.input.audio,self)
        session.output.audio=self.output
        self.on_limit=on_limit
        self.watchdog=asyncio.create_task(self._watch())

    def fail(self,reason):
        if not self.active: return
        self.active=False
        self.manifest.cause=reason
        self.manifest.capture='partial'
        # No filesystem/fsync in a frame callback. The durable initial state is
        # recording, so a hard crash before the watchdog flush remains partial.
        if reason in ('duration_limit','size_limit') and self.on_limit:
            result=self.on_limit()
            if asyncio.iscoroutine(result): asyncio.create_task(result)

    def push(self,channel,stamp,frame,*,frame_offset=0.,duration=None):
        if not self.active: return
        # SDK/sinks can report seconds of played PCM at once. Inspect metadata,
        # then take zero-copy views and bounded copies; never bytes(the whole frame).
        rate=frame.sample_rate;channels=frame.num_channels
        if not 8000<=rate<=192000 or not 1<=channels<=2 or frame.samples_per_channel<=0 or frame.duration>60 or frame.data.nbytes!=frame.samples_per_channel*channels*2:
            self.fail('frame_malformed');return
        duration=frame.duration-frame_offset if duration is None else duration
        if frame_offset<0 or duration<0 or frame_offset+duration>frame.duration+.001:
            self.fail('frame_malformed');return
        if stamp+duration-self.t0>self.max_duration:
            self.fail('duration_limit');return
        if (stamp+duration-self.t0)*16000*4+44>self.max_bytes:
            self.fail('size_limit');return
        view=frame.data.cast('B')
        begin=round(frame_offset*rate);end=min(frame.samples_per_channel,round((frame_offset+duration)*rate))
        step=min(max(1,round(rate*.04)),(MAX_PACKET-HEADER.size)//(channels*2))
        for sample in range(begin,end,step):
            count=min(step,end-sample)
            data=view[sample*channels*2:(sample+count)*channels*2].tobytes()
            part=rtc.AudioFrame(data,rate,channels,count)
            if not self.encoder.push(channel,stamp+(sample-begin)/rate,part):
                self.fail(self.encoder.cause);return

    async def _watch(self):
        while not self.closed:
            if self.store.tombstoned(self.manifest.recording_id): self.fail('cancelled')
            elif time.time()-self.t0>=self.max_duration: self.fail('duration_limit')
            else:
                result=self.encoder.poll()
                if result: self.fail(result.get('cause','encoder_failed'))
            if not self.active and not self.failure_saved:
                from .worker import file_task
                try:
                    await file_task('save',self.store.root,self.manifest,timeout=1)
                    self.failure_saved=True
                except Exception: pass
            await asyncio.sleep(.1)

    async def close(self,*,normal=True,timeout=5):
        if self.closed: return self.manifest
        self.closed=True
        self.active=False
        deadline=time.monotonic()+timeout
        try:
            if self.watchdog:
                self.watchdog.cancel()
                await asyncio.gather(self.watchdog,return_exceptions=True)
            pending=bool(self.output and self.output.frames)
            result=await self.encoder.close(timeout=max(.05,deadline-time.monotonic()-1))
            for key in ('size','sha256','duration'):
                if key in result: setattr(self.manifest,key,result[key])
            cause=self.manifest.cause if self.manifest.cause!='none' else result['cause']
            if cause=='none' and pending: cause='playback_unconfirmed'
            if cause=='none' and not normal: cause='session_close_failed'
            self.manifest.cause=cause
            self.manifest.capture='finalized' if cause=='none' and self.manifest.duration>0 else ('partial' if self.manifest.size>44 else 'failed')
            self.manifest.delivery='pending' if self.manifest.size>44 else 'failed'
            if self.store.tombstoned(self.manifest.recording_id): self.manifest.delivery='cancelled'
            self.manifest.ended_at=now()
            from .worker import file_task
            try:
                await file_task('save',self.store.root,self.manifest,timeout=max(.01,deadline-time.monotonic()-.05))
            except (TimeoutError,ValueError,OSError):
                # The initial recording manifest remains discoverable. Recovery
                # will inspect it as an orphan; never claim a durable final ack.
                self.manifest.capture='unknown'
                self.manifest.cause='manifest_close_unconfirmed'
            return self.manifest
        finally:
            self.locks.close()
