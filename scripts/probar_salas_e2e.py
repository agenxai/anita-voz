"""Synthetic transport client against the local fixture agent; no sound devices."""
import asyncio
import json
import os
from pathlib import Path
import time
from uuid import uuid4
import wave
import aiohttp
from dotenv import load_dotenv
from livekit import rtc
from anita.rooms.config import RoomSettings


async def run():
    load_dotenv('.env.local');load_dotenv('.env.rooms.local',override=True)
    settings=RoomSettings.load();headers={'X-Anita-Control':settings.control_secret,'X-Anita-Owner':uuid4().hex,'Idempotency-Key':str(uuid4())}
    base='http://127.0.0.1:3005';room=rtc.Room();tasks=[];received=bytearray();messages=[];source=None
    async with aiohttp.ClientSession(headers=headers,timeout=aiohttp.ClientTimeout(total=30)) as client:
        async def request(path,method='GET'):
            async with client.request(method,base+path) as response:
                if response.status>=300:raise RuntimeError('api_'+str(response.status))
                return await response.json()
        row=await request('/calls','POST');cid=row['call_id'];path='/calls/'+cid
        token=await request(path+'/token','POST')
        async def consume(track):
            async for event in rtc.AudioStream(track,sample_rate=16000,num_channels=1,capacity=100):
                if len(received)<16000*2*120:received.extend(event.frame.data.cast('B'))
        @room.on('track_subscribed')
        def subscribed(track,*_):tasks.append(asyncio.create_task(consume(track)))
        async def transcript(reader,identity):
            messages.append({'identity':identity,'text':await reader.read_all()})
        room.register_text_stream_handler('lk.transcription',lambda r,i:tasks.append(asyncio.create_task(transcript(r,i))))
        result={'call_id':cid,'passed':False,'started_at':time.time()}
        try:
            await room.connect(token['serverUrl'],token['participantToken'])
            source=rtc.AudioSource(24000,1)
            track=rtc.LocalAudioTrack.create_audio_track('microphone',source)
            await room.local_participant.publish_track(track,rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
            async with asyncio.timeout(40):
                while True:
                    row=await request(path)
                    if row['state']=='active' and len(received)>16000:break
                    if row['state'] in ('closed','failed'):raise RuntimeError('call_closed_early')
                    await asyncio.sleep(.5)
            # active is now emitted only after greeting playout/input readiness.
            await asyncio.sleep(.5)
            marker=int(os.getenv('ANITA_ROOMS_FIXTURE_MARKER','0'))
            if marker:
                import math,struct
                for block in range(25):
                    data=struct.pack('<480h',*(int(8000*math.sin(2*math.pi*marker*(block*480+i)/24000)) for i in range(480)))
                    await source.capture_frame(rtc.AudioFrame(data,24000,1,480))
                await source.wait_for_playout();await asyncio.sleep(.3)
            with wave.open('verificaciones/recordings-solicitud.wav') as file:
                rate=file.getframerate()
                while data:=file.readframes(rate//50):
                    await source.capture_frame(rtc.AudioFrame(data,rate,1,len(data)//2))
            await source.wait_for_playout();await asyncio.sleep(2)
            async with asyncio.timeout(55):
                while not any(p.attributes.get('lk.agent.state')=='listening' for p in room.remote_participants.values()):
                    await asyncio.sleep(.25)
            if os.getenv('ANITA_ROOMS_FIXTURE_SHORT')!='true':
                phone=Path('livekit-infra/spike/telefono-completo.wav')
                with wave.open(str(phone if phone.exists() else Path('verificaciones/recordings-telefono.wav'))) as file:
                    rate=file.getframerate()
                    while data:=file.readframes(rate//50):
                        await source.capture_frame(rtc.AudioFrame(data,rate,1,len(data)//2))
                await source.wait_for_playout();await asyncio.sleep(15)
            result['hung_up_at']=time.time()
            started=time.monotonic();await room.disconnect();await request(path+'/end','POST')
            async with asyncio.timeout(125):
                while True:
                    row=await request(path)
                    if row['delivery'] in ('verified','failed','missing_trace'):break
                    await asyncio.sleep(1)
            result.update(row);result['delivery_seconds']=time.monotonic()-started
            result['finished_at']=time.time()
            result['received_frames']=len(received)//2;result['transcript_messages']=len(messages)
            result['passed']=row['delivery']=='verified' and len(messages)>=2 and len(received)>32000
        finally:
            await room.disconnect()
            try:await request(path+'/end','POST')
            except Exception:pass
            if source:await source.aclose()
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            label=os.getenv('ANITA_ROOMS_FIXTURE_LABEL','e2e')
            if not label.replace('-','').isalnum():raise ValueError('fixture_label')
            output=Path('livekit-infra/spike')/(label+'.json');output.write_text(json.dumps(result,indent=2));output.chmod(0o600)
            (Path('livekit-infra/spike')/(label+'-messages.json')).write_text(json.dumps(messages))
            with wave.open(str(Path('livekit-infra/spike')/(cid+'-received.wav')),'wb') as output:
                output.setnchannels(1);output.setsampwidth(2);output.setframerate(16000);output.writeframes(received)
        print(json.dumps(result))
        if not result['passed']:raise RuntimeError('e2e_failed')

if __name__=='__main__':
    os.umask(0o077);asyncio.run(run())
