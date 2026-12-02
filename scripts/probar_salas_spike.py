"""Synthetic two-participant Egress gate; never opens microphone, OpenAI or Twenty."""
import asyncio
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4
from dotenv import load_dotenv
from livekit import api,rtc
from livekit.protocol import egress
from anita.rooms.config import RoomSettings
from anita.rooms.livekit import Transport


async def tone(source,frequency,seconds=3):
    import array
    for index in range(int(seconds*50)):
        samples=array.array('h',[int(10000*math.sin(2*math.pi*frequency*(index*960+i)/48000)) for i in range(960)])
        await source.capture_frame(rtc.AudioFrame(samples.tobytes(),48000,1,960))
    await source.wait_for_playout()


async def run():
    load_dotenv('.env.local');load_dotenv('.env.rooms.local',override=True)
    settings=RoomSettings.load();transport=Transport(settings)
    identifier=uuid4().hex
    row={'call_id':str(uuid4()),'room_name':'spike-'+identifier,'participant_identity':'user-'+identifier,
         'agent_identity':'agent-'+identifier,'object_key':'spike/'+identifier+'/original.ogg'}
    rooms=[];sources=[];eid=None;result={'fixture':'tones_440_user_880_agent','passed':False}
    try:
        await transport.create(row)
        for identity in (row['participant_identity'],row['agent_identity']):
            room=rtc.Room();rooms.append(room)
            token=api.AccessToken(settings.key,settings.secret).with_identity(identity).with_grants(api.VideoGrants(room_join=True,room=row['room_name'])).to_jwt()
            await room.connect(settings.url,token)
            source=rtc.AudioSource(48000,1);sources.append(source)
            track=rtc.LocalAudioTrack.create_audio_track('microphone',source)
            await room.local_participant.publish_track(track,rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        started=time.monotonic()
        info=await transport.start(row);eid=info.egress_id
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            candidates=await transport.egresses(row)
            info=next((x for x in candidates if x.egress_id==eid),info)
            if info.status==egress.EGRESS_ACTIVE: break
            if info.status in (egress.EGRESS_FAILED,egress.EGRESS_ABORTED): raise RuntimeError('egress_start_failed_'+str(info.error_code))
            await asyncio.sleep(.25)
        else: raise TimeoutError('readiness_timeout')
        result['readiness_seconds']=time.monotonic()-started
        # Both tracks exist with no speech. First non-silent frames only after ACTIVE.
        await asyncio.gather(tone(sources[0],440),tone(sources[1],880))
        await asyncio.sleep(1)
        await transport.stop(eid)
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            info=next((x for x in await transport.egresses(row) if x.egress_id==eid),info)
            if info.status in (egress.EGRESS_COMPLETE,egress.EGRESS_FAILED,egress.EGRESS_ABORTED,egress.EGRESS_LIMIT_REACHED): break
            await asyncio.sleep(.5)
        result.update({'egress_id':eid,'status':info.status,'files':[{'size':f.size,'duration':f.duration} for f in info.file_results],
            'object_key':row['object_key'],'room_name':row['room_name']})
        from anita.integrations.s3_archive import client
        import wave
        import numpy as np
        directory=Path('livekit-infra/spike')
        original=directory/(identifier+'.ogg');wav=directory/(identifier+'.wav')
        s3=client(settings.s3_endpoint,settings.s3_key,settings.s3_secret)
        response=s3.get_object(Bucket=settings.bucket,Key=row['object_key'])
        try:
            with original.open('xb') as file:
                size=0
                while block:=response['Body'].read(65536):
                    size+=len(block)
                    if size>10*1024*1024:raise ValueError('spike_original_oversize')
                    file.write(block)
        finally:response['Body'].close()
        proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-i',str(original),'-ar','16000','-ac','2','-c:a','pcm_s16le',str(wav),stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        try:await asyncio.wait_for(proc.wait(),15)
        finally:
            if proc.returncode is None:proc.kill();await proc.wait()
        if proc.returncode:raise ValueError('spike_decode_failed')
        with wave.open(str(wav)) as file:
            signal=np.frombuffer(file.readframes(file.getnframes()),dtype='<i2').reshape(-1,2)
            rate=file.getframerate()
        metrics=[]
        for channel,freq in enumerate((440,880)):
            values=signal[:,channel].astype(float);spectrum=np.abs(np.fft.rfft(values))
            bins=np.fft.rfftfreq(len(values),1/rate);peak=float(bins[np.argmax(spectrum)])
            energy=np.sqrt(np.mean(values.reshape(-1) ** 2))
            active=sum(np.sqrt(np.mean(chunk**2))>100 for chunk in np.array_split(values,max(1,len(values)//320)))*.02
            metrics.append({'peak_hz':peak,'rms':float(energy),'active_seconds':float(active),'role_ok':bool(abs(peak-freq)<4 and active>=2.8)})
        result['channels']=metrics;result['format']={'channels':2,'sample_rate':rate,'frames':len(signal)}
        result['passed']=info.status==egress.EGRESS_COMPLETE and all(m['role_ok'] for m in metrics)
    finally:
        for room in rooms: await room.disconnect()
        for source in sources: await source.aclose()
        if eid:
            try: await transport.stop(eid)
            except Exception: pass
        try: await transport.delete(row)
        except Exception: pass
        await transport.close()
        output=Path('livekit-infra/spike/result.json');output.write_text(json.dumps(result,indent=2));os.chmod(output,0o600)
    print(json.dumps(result))
    if not result['passed']: raise RuntimeError('spike_failed')

if __name__=='__main__':
    os.umask(0o077);asyncio.run(run())
