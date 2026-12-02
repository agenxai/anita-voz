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
    session=None;observation=None;tokens=None;watch=None;claim=None
    try:
        await control.open();await control.initialize()
        cid=identifier(json.loads(ctx.job.metadata)['call_id'])
        # Claim before creating a session, Realtime connection, history or trace.
        claim=await control.claim(cid,ctx.job.id,ctx.room.name)
        if not claim:raise RuntimeError('room_job_claim_rejected')
        from anita.rooms.admission import admit
        await admit(control,cid,settings)
        await ctx.connect()
        session=create_session();claim['control']=control
        closed=asyncio.Event()
        session.on('close',lambda _:closed.set())
        await prepare_history(ctx,session,room_call=claim)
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
        if watch:
            watch.cancel()
            await asyncio.gather(watch,return_exceptions=True)
        if observation and tokens:observation.deactivate(tokens)
        if claim:await on_session_end(ctx)
        await control.close()
