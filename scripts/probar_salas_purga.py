"""Real owned-room purge while capturing; synthetic PCM, no model/CRM/devices.

Requires the isolated room test DB and existing synthetic verified source RID.
Creates two v1 fixture references to its already-uploaded media and proves they
and every pre-existing Egress object survive purging two new v2 captures.
"""
import asyncio
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from unittest.mock import patch
from uuid import uuid4
from dotenv import load_dotenv
from botocore.exceptions import ClientError
from livekit import api,rtc
from livekit.protocol import egress
from anita.config import load_environment,get_settings
from anita.integrations.history_postgres import HistoryPostgres
from anita.integrations.langfuse_media import LangfuseMedia,MediaError
from anita.integrations.langfuse_maintenance import DockerMediaCatalog
from anita.integrations.s3_archive import client,inventory
from anita.observability.runtime import ConversationObservation
from anita.recordings.purge import purge
from anita.recordings.recovery import AUDIO_FILES
from anita.recordings.store import Store,RoomManifest,private_directory,atomic_json
from anita.rooms.config import RoomSettings
from anita.rooms.livekit import Transport
from anita.rooms.repository import Control
from anita.rooms.purge import cancel_room
from anita.rooms.service import RoomService
from anita.rooms.worker import Publisher
from anita.services.history import HistoryRecorder
from scripts.probar_salas_spike import tone


def absent(s3,bucket,key):
    try:s3.head_object(Bucket=bucket,Key=key)
    except ClientError as error:
        if error.response['ResponseMetadata']['HTTPStatusCode']==404:return True
        raise
    return False


async def wait_for(function,predicate,seconds=40):
    async with asyncio.timeout(seconds):
        while True:
            try:value=await function()
            except MediaError as error:
                if error.code not in ('not_found','observation_not_verified'):raise
                await asyncio.sleep(.25);continue
            if predicate(value):return value
            await asyncio.sleep(.25)


async def protected_v1(store,history,media,base):
    # The source is an explicitly synthetic commercial fixture, never a human RID.
    source=store.load(os.environ.get('ANITA_ROOMS_PURGE_SOURCE_RID','52ce067b-973b-4c3c-873b-d2fcbdab0bbb'))
    if source.source!='livekit_room' or not source.verified:raise ValueError('verified_synthetic_source_required')
    if source.conversation_id!=os.environ.get('ANITA_ROOMS_PURGE_SOURCE_CID','2e5ce350-e698-47fb-ab01-40df8bc8e46d'):
        raise ValueError('owned_synthetic_source_required')
    identity=await history.get_recording_identity(source.conversation_id)
    if not identity or identity['lifecycle']=='active':raise ValueError('isolated_closed_source_required')
    recorder=await HistoryRecorder(history,base.history_directory).start({'channel':'purge_fixture_no_model'})
    observation=ConversationObservation(recorder.conversation_id,base)
    if not observation.root:raise ValueError('fixture_observability_required')
    context=observation.root.get_span_context();trace_id=f'{context.trace_id:032x}';parent=f'{context.span_id:016x}'
    await recorder.close(reason='fixture_completed');await observation.close(history)
    sentinels=[]
    for _ in range(2):
        manifest=store.create(recorder.conversation_id,trace_id,parent,source='synthetic')
        shutil.copyfile(store.path(source.recording_id,'audio.wav'),store.path(manifest.recording_id,'audio.wav'))
        store.path(manifest.recording_id,'audio.wav').chmod(0o600)
        for key in ('sha256','size','duration','media_id'):setattr(manifest,key,getattr(source,key))
        manifest.capture='finalized';manifest.delivery='verified';manifest.verified=True;store.save(manifest)
        async with asyncio.timeout(35):
            while True:
                try:await media.trace(manifest);break
                except Exception:await asyncio.sleep(.5)
        registered=await media.upload_url(manifest)
        if registered['mediaId']!=manifest.media_id or registered.get('uploadUrl'):
            raise ValueError('existing_shared_media_required')
        await media.publish(manifest)
        await wait_for(lambda:media.verify_observation(manifest),lambda _:True)
        sentinels.append(manifest)
    catalog=DockerMediaCatalog('anita-langfuse-postgres-1',base.langfuse_project_id)
    refs=await catalog.references(sentinels[0])
    if not refs['own'] or refs['other_refs']<2:raise ValueError('shared_fixture_not_ingested')
    hashes={m.recording_id:hashlib.sha256(store.path(m.recording_id,'manifest.json').read_bytes()).hexdigest() for m in sentinels}
    return sentinels,catalog,refs,hashes


async def capture_and_purge(store,control,settings,history,media,backup_mode):
    transport=Transport(replace(settings,s3_internal_endpoint='http://127.0.0.1:9') if backup_mode else settings)
    row=await control.create(uuid4().hex,str(uuid4()));cid=str(row['call_id'])
    # Use the product effect lock while this harness supplies the two STANDARD
    # participants instead of dispatching a model job. The worker may be running.
    effect_lock=RoomService(control,transport).effect_lock(cid)
    if not await effect_lock.__aenter__():raise ValueError('fixture_effect_lock_busy')
    await control.reserve(cid,100*1024**3)
    claim=await control.claim(cid,'fixture-'+uuid4().hex,row['room_name'])
    rid=str(uuid4());private_directory(store.directory(rid));agent='agent-'+uuid4().hex
    manifest=RoomManifest(rid,str(uuid4()),uuid4().hex,uuid4().hex[:16],uuid4().hex[:16],
        call_id=cid,room_name=row['room_name'],user_identity=row['participant_identity'],agent_identity=agent,
        object_key=f'rooms/{cid}/{rid}/original.ogg')
    store.save(manifest);await control.bind(cid,claim['claim_token'],manifest,agent)
    rooms=[];sources=[];tasks=[];eid=None;observed={};started=time.monotonic()
    raw=client(settings.s3_endpoint,settings.s3_key,settings.s3_secret)
    backup=settings.directory.absolute()/'backup'/manifest.object_key
    try:
        room_info=await transport.create(row)
        await control.patch(cid,room_sid=room_info.sid,dispatch_id='fixture-'+uuid4().hex)
        for identity in (manifest.user_identity,manifest.agent_identity):
            room=rtc.Room();rooms.append(room)
            token=api.AccessToken(settings.key,settings.secret).with_identity(identity).with_grants(api.VideoGrants(room_join=True,room=manifest.room_name)).to_jwt()
            await room.connect(settings.url,token);source=rtc.AudioSource(48000,1);sources.append(source)
            await room.local_participant.publish_track(rtc.LocalAudioTrack.create_audio_track('microphone',source),rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        await control.recording(cid,start_intent=True);row=await control.get(cid)
        info=await transport.start(row);eid=info.egress_id;await control.adopt_egress(cid,eid)
        async def own_egress():return next(x for x in await transport.egresses(row) if x.egress_id==eid)
        await wait_for(own_egress,lambda i:i.status==egress.EGRESS_ACTIVE)
        await control.recording(cid,capture='active');await control.patch(cid,state='active')
        for source,freq in zip(sources,(440,880)):tasks.append(asyncio.create_task(tone(source,freq,15)))
        await asyncio.sleep(2)
        assert not any(t.done() for t in tasks)
        # Managed temporary canaries emulate an interrupted local writer. Their
        # removal is distinguished from the real native Egress producer below.
        for name in AUDIO_FILES:store.path(rid,name).write_bytes(b'owned-temporary-fixture')
        await effect_lock.__aexit__(None,None,None);effect_lock=None
        class ObservedS3:
            def delete_object(self,**kwargs):
                if kwargs.get('Key')!=manifest.object_key:raise ValueError('purge_target_escape')
                observed['primary_present_before_delete']=not absent(raw,settings.bucket,manifest.object_key)
                observed['backup_present_before_delete']=backup.is_file()
                if backup.is_file():
                    observed['backup_bytes']=backup.stat().st_size
                    observed['backup_sha256']=hashlib.sha256(backup.read_bytes()).hexdigest()
                observed['native_metadata_present']=(backup.parent/(eid+'.json')).is_file()
                observed['delete_calls']=observed.get('delete_calls',0)+1
                return raw.delete_object(**kwargs)
        purged_at=time.monotonic()
        with patch('anita.integrations.s3_archive.client',return_value=ObservedS3()):
            await cancel_room(store,rid,remove_original=True)
        result=await purge(store,rid,media,repository=history)
        assert result and result.deletion=='verified' and result.local_purged
        current=await control.get(cid);terminal=await own_egress()
        assert terminal.status in (egress.EGRESS_COMPLETE,egress.EGRESS_FAILED,egress.EGRESS_ABORTED,egress.EGRESS_LIMIT_REACHED)
        assert current['cancelled'] and current['tombstone'] and store.tombstoned(rid)
        assert absent(raw,settings.bucket,manifest.object_key) and not backup.exists()
        assert not (backup.parent/(eid+'.json')).exists()
        assert all(not store.path(rid,name).exists() for name in AUDIO_FILES)
        assert not await transport.rooms(manifest.room_name)
        # Fresh publisher instances model restart, using the actual repository and
        # real destinations; cancellation must preempt normalization/upload effects.
        for _ in range(2):await Publisher(control,store,history,media).process(cid)
        await asyncio.sleep(2)
        assert absent(raw,settings.bucket,manifest.object_key) and not backup.exists()
        assert observed['backup_present_before_delete'] if backup_mode else observed['primary_present_before_delete']
        return dict(call_id=cid,recording_id=rid,egress_id=eid,backup_mode=backup_mode,
            purge_during_active_tones=True,terminal_status=terminal.status,purge_seconds=time.monotonic()-purged_at,
            tombstone=True,deletion=result.deletion,original_absent=True,backup_absent=True,metadata_absent=True,
            local_managed_files_absent=True,temporary_canaries=True,no_resurrection_after_fresh_publishers=True,
            observed=observed,passed=True)
    finally:
        if effect_lock:await effect_lock.__aexit__(None,None,None)
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        for room in rooms:await room.disconnect()
        for source in sources:await source.aclose()
        if eid:
            try:await transport.stop(eid)
            except Exception:pass
        try:await transport.delete(row)
        except Exception:pass
        await transport.close()


async def run():
    load_environment();load_dotenv('.env.rooms.local',override=True);load_dotenv('.env.rooms-test.local',override=True)
    if not os.getenv('HISTORY_TEST_DATABASE_URL') or os.environ['HISTORY_DATABASE_URL']!=os.environ['HISTORY_TEST_DATABASE_URL']:raise ValueError('isolated_database_required')
    settings=RoomSettings.load();base=get_settings();store=Store(base.recording_directory)
    control=Control(settings.database_url);history=HistoryPostgres(settings.database_url)
    await control.open();await control.initialize();await history.open();await history.initialize()
    raw=client(settings.s3_endpoint,settings.s3_key,settings.s3_secret)
    before=await asyncio.to_thread(inventory,raw,settings.bucket)
    try:
        async with LangfuseMedia(base.langfuse_base_url,base.langfuse_public_key,base.langfuse_secret_key) as media:
            protected,catalog,refs,hashes=await protected_v1(store,history,media,base)
            cases=[]
            for backup in (False,True):cases.append(await capture_and_purge(store,control,settings,history,media,backup))
            after=await asyncio.to_thread(inventory,raw,settings.bucket)
            assert all(after.get(k)==v for k,v in before.items())
            for manifest in protected:
                assert hashlib.sha256(store.path(manifest.recording_id,'manifest.json').read_bytes()).hexdigest()==hashes[manifest.recording_id]
                assert not store.tombstoned(manifest.recording_id)
                await media.verify_media(manifest);await media.verify_observation(manifest)
            after_refs=await catalog.references(protected[0]);assert after_refs==refs
            result={'cases':cases,'preexisting_egress_objects_unchanged':len(before),
                'protected_v1_recording_ids':[m.recording_id for m in protected],
                'protected_shared_media_id':protected[0].media_id,'shared_other_refs':refs['other_refs'],
                'shared_references_unchanged':True,'v1_manifests_unchanged':True,'shared_media_download_hash_verified':True,
                'no_models_or_crm':True,'passed':True}
            atomic_json(Path('verificaciones/salas-purga-v2-real.json'),result);print(json.dumps(result))
    finally:await control.close();await history.close()

if __name__=='__main__':
    os.umask(0o077);asyncio.run(run())
