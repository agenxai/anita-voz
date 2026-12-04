"""One claimed job per room, recording readiness before any greeting/input."""
import asyncio
import json
from livekit.agents import room_io
from anita.rooms.config import RoomSettings
from anita.rooms.repository import Control
from anita.recordings.store import identifier


async def room_entrypoint(ctx):
    from anita.assistant import Anita,create_session,prepare_history,on_session_end,_histories
    from anita.prompts import GREETING_INSTRUCTIONS
    settings=RoomSettings.load();control=Control(settings.database_url)
    lease=None
    session=None;observation=None;tokens=None;watch=None;claim=None;transport=None
    try:
        await control.open();await control.initialize()
        try:metadata=json.loads(ctx.job.metadata or '{}')
        except (ValueError,TypeError):raise RuntimeError('room_job_metadata_invalid') from None
        if not isinstance(metadata,dict):raise RuntimeError('room_job_metadata_invalid')
        if 'call_id' in metadata:
            cid=identifier(metadata['call_id'])
            # Web metadata never authorizes a native SIP call.
            claim=await control.claim(cid,ctx.job.id,ctx.room.name)
            if not claim:raise RuntimeError('room_job_claim_rejected')
            from anita.rooms.admission import admit
            await admit(control,cid,settings)
        else:
            from anita.rooms.sip import SIPSettings,identify
            from anita.rooms.livekit import Transport
            from anita.rooms.admission import available_capacity
            from anita.rooms.maintenance import admission
            lease=admission();lease.__enter__()
            sip_settings=SIPSettings.load();transport=Transport(settings)
            identity=await identify(ctx,transport,sip_settings)
            claim=await control.adopt_sip(identity,ctx.job.id,available_capacity(settings))
            if not claim:raise RuntimeError('sip_duplicate_job')
            cid=str(claim['call_id'])
            if claim['state']!='preparing':raise RuntimeError('spool_capacity')
        # Recheck native presence after connecting, before model/history/CRM effects.
        await ctx.connect()
        if claim.get('origin')=='sip':
            current=await identify(ctx,transport,sip_settings)
            if current.transport_key!=identity.transport_key:raise RuntimeError('sip_identity_changed')
        session=create_session();claim['control']=control
        closed=asyncio.Event()
        session.on('close',lambda _:closed.set())
        await prepare_history(ctx,session,room_call=claim,
            sip_caller_id=current.caller_id if claim.get('origin')=='sip' else None)
        state=_histories.get(ctx);observation=state[2].observation
        if observation:tokens=observation.activate()
        session.input.set_audio_enabled(False)
        await session.start(agent=Anita(),room=ctx.room,record=False,room_options=room_io.RoomOptions(
            participant_identity=claim['participant_identity'],close_on_disconnect=True,
            delete_room_on_close=False,video_input=False,text_input=False,
            audio_output=room_io.AudioOutputOptions(track_name='anita-audio'),
            text_output=room_io.TextOutputOptions(sync_transcription=True)))
        async def supervise():
            while True:
                if closed.is_set():
                    await control.end(cid)
                    return
                row=await control.get(cid)
                if not row or row['state'] in ('closing','closed','failed','abandoned') or row['tombstone']:
                    await session.aclose();return
                await asyncio.sleep(.5)
        watch=asyncio.create_task(supervise())
        async with asyncio.timeout(35):
            while True:
                row=await control.get(cid)
                if row['capture']=='active':break
                if row['state'] in ('closing','closed','failed','abandoned'):raise RuntimeError('room_recording_not_ready')
                await asyncio.sleep(.2)
        await session.generate_reply(instructions=GREETING_INSTRUCTIONS)
        session.input.set_audio_enabled(True)
        await control.patch(cid,state='active')
        # Keep control/supervision alive for the actual session, not only startup.
        await watch
    except BaseException:
        if session:
            state=_histories.get(ctx)
            if state:state[2].gaps.add('room_session_ended');state[2].reason='room_session_ended'
            await session.aclose()
        if claim:await control.end(cid)
        raise
    finally:
        try:
            if watch:
                watch.cancel()
                await asyncio.gather(watch,return_exceptions=True)
            if observation and tokens:observation.deactivate(tokens)
            if claim:await on_session_end(ctx)
            if transport:await transport.close()
            await control.close()
        finally:
            if lease is not None:lease.__exit__(None,None,None)
