"""Continuous reconciliation/publication outside jobs; restart resumes durable work."""
import asyncio
import json
import os
import signal
import sys
import time
from aiohttp import web
from dotenv import load_dotenv
from livekit.protocol import egress
from anita.config import load_environment,get_settings
from anita.rooms.config import RoomSettings
from anita.rooms.repository import Control
from anita.rooms.livekit import Transport
from anita.rooms.service import RoomService
from anita.rooms.api import application
from anita.recordings.store import Store,now,Busy
from anita.recordings.processor import Processor
from anita.integrations.history_postgres import HistoryPostgres
from anita.integrations.langfuse_media import LangfuseMedia,MediaError


async def remove_decoders(rid):
    from anita.rooms.media import decoder_names
    for name in decoder_names(rid):
        proc=await asyncio.create_subprocess_exec('docker','rm','-f',name,
            stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        try:await asyncio.wait_for(proc.wait(),5)
        finally:
            if proc.returncode is None:proc.kill();await proc.wait()


async def cleanup_orphans(store):
    for manifest in store.list():
        if manifest.schema_version!=2:continue
        try:
            with store.lock(manifest.recording_id):await remove_decoders(manifest.recording_id)
        except Busy:pass


async def normalize(store,manifest,row,lock_fd=None):
    env=dict(os.environ,ANITA_RECORDING_DIRECTORY=str(store.root))
    # Separate process group lets cancellation kill ffmpeg descendants as well.
    proc=await asyncio.create_subprocess_exec(sys.executable,'-m','anita.rooms.media',manifest.recording_id,
        str(row['expected_size'] or 0),env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,start_new_session=True,
        pass_fds=(lock_fd,) if lock_fd is not None else ())
    try:
        stdout,_=await asyncio.wait_for(proc.communicate(),65)
        if len(stdout)>8192:raise ValueError('normalization_failed')
        result=json.loads(stdout)
        if proc.returncode:
            import re
            code=result.get('error','normalization_failed')
            raise ValueError(code if re.fullmatch('[a-z_]{1,64}',code) else 'normalization_failed')
        for key,value in result.items():setattr(manifest,key,value)
    finally:
        if proc.returncode is None:
            os.killpg(proc.pid,signal.SIGKILL);await proc.wait()
        await remove_decoders(manifest.recording_id)


class Publisher:
    def __init__(self,control,store,history,media):
        self.control=control;self.store=store;self.history=history;self.media=media

    async def process(self,cid):
        c=self.control;row=await c.get(cid)
        if not row['recording_id']:return
        rid=str(row['recording_id'])
        if row['cancelled'] or row['tombstone']:
            self.store.tombstone(rid);return
        if row.get('state') in ('closed','failed','abandoned') and not row['start_intent'] and not row['egress_id']:
            # Closing serialized with the producer proves no external start was
            # attempted. No Egress terminal event can ever arrive for this RID.
            with self.store.lock(rid):
                manifest=self.store.load(rid)
                if self.store.tombstoned(rid):return
                manifest.capture='missing';manifest.delivery='failed';manifest.cause='capture_not_started'
                manifest.ended_at=manifest.ended_at or now();self.store.save(manifest)
            await c.recording(cid,capture='missing',delivery='failed',cause='capture_not_started');return
        if row['terminal_status'] is None:return
        if row['delivery'] in ('verified','cancelled','failed','missing_trace'):return
        token=await c.lease(cid)
        if not token:return
        try:
            manifest=self.store.load(rid)
            if self.store.tombstoned(rid):await c.end(cid,cancel=True);return
            async with self.history.pool.connection() as conn:
                deleted=await (await conn.execute('SELECT 1 FROM history_tombstones WHERE conversation_id=%s',(manifest.conversation_id,))).fetchone()
            if deleted:
                self.store.tombstone(rid);await c.end(cid,cancel=True);return
            if not manifest.sha256:
                if manifest.processing_attempts>=5:
                    manifest.capture='missing' if manifest.delivery_error in ('original_unavailable','backup_expected_size_missing') else 'failed'
                    manifest.delivery='failed';manifest.cause=manifest.delivery_error if manifest.delivery_error!='none' else 'processing_exhausted'
                    self.store.save(manifest)
                    await c.recording(cid,fence=token,capture=manifest.capture,delivery='failed',cause=manifest.cause);return
                if manifest.next_processing_attempt>time.time():return
                with self.store.lock(rid) as lock_fd:
                    manifest.processing_attempts+=1;manifest.next_processing_attempt=time.time()+min(300,5*2**(manifest.processing_attempts-1));self.store.save(manifest)
                    await c.recording(cid,fence=token,delivery='normalizing')
                    await normalize(self.store,manifest,row,lock_fd)
                    latest=await c.get(cid)
                    if latest['cancelled'] or latest['tombstone'] or self.store.tombstoned(rid):return
                    manifest.egress_id=row['egress_id']
                    both=manifest.channel0_active_frames>100 and manifest.channel1_active_frames>100
                    manifest.capture='finalized' if row['terminal_status']==egress.EGRESS_COMPLETE and both else 'partial'
                    manifest.cause='none' if manifest.capture=='finalized' else ('unilateral_audio' if not both else 'egress_failed')
                    manifest.ended_at=now();manifest.delivery='pending';self.store.save(manifest)
                    await c.recording(cid,fence=token,capture=manifest.capture,delivery='pending')
            history=await self.history.get_recording_identity(manifest.conversation_id)
            if history and history.get('lifecycle')=='active' and row.get('state') in ('closed','failed','abandoned'):
                # Journal flock + host/PID proof in recover, never a lease timeout,
                # decide whether a crashed owner can become abandoned. Scope the
                # replay to this room; it neither invokes tools nor reconstructs IO.
                from anita.services.history import recover
                await recover(self.history,get_settings().history_directory,
                    conversation_ids={manifest.conversation_id})
                history=await self.history.get_recording_identity(manifest.conversation_id)
            if not history or history.get('lifecycle')=='active':
                from datetime import datetime,timezone
                elapsed=(datetime.now(timezone.utc)-row['updated_at']).total_seconds()
                if elapsed>600:
                    with self.store.lock(rid):
                        manifest.delivery='failed';manifest.delivery_error='history_unavailable';self.store.save(manifest)
                await c.recording(cid,fence=token,delivery='failed' if elapsed>600 else 'waiting_history',
                    cause='history_unavailable' if elapsed>600 else 'none');return
            # Ingestion latency is a wait, not a failed upload attempt/missing_trace.
            try:await self.media.trace(manifest)
            except MediaError as error:
                if error.code in ('not_found','missing_trace'):
                    from datetime import datetime,timezone
                    async with self.history.pool.connection() as conn:
                        deleted=await (await conn.execute('SELECT 1 FROM history_tombstones WHERE conversation_id=%s',(manifest.conversation_id,))).fetchone()
                    elapsed=(datetime.now(timezone.utc)-row['updated_at']).total_seconds()
                    if deleted or elapsed>600:
                        with self.store.lock(rid):
                            if self.store.tombstoned(rid):return
                            manifest.delivery='missing_trace';manifest.delivery_error='missing_trace';self.store.save(manifest)
                    await c.recording(cid,fence=token,delivery='missing_trace' if deleted or elapsed>600 else 'waiting_trace');return
                raise
            result=await Processor(self.store,self.history,self.media).process(rid)
            if result:
                latest=await c.get(cid)
                if not latest['cancelled'] and not latest['tombstone']:
                    await c.recording(cid,fence=token,delivery=result.delivery)
        except Busy:pass
        except Exception as error:
            # Keep errors technical and bounded; no EgressInfo/S3 responses in logs/SQL.
            import re
            code=str(error) if isinstance(error,ValueError) and re.fullmatch('[a-z_]{1,64}',str(error)) else 'processing_pending'
            if 'manifest' in locals() and not self.store.tombstoned(rid):
                try:
                    with self.store.lock(rid):
                        # Processor may already have committed publication after
                        # this coroutine loaded its earlier manifest snapshot.
                        manifest=self.store.load(rid)
                        if not manifest.verified:
                            manifest.delivery_error=code;manifest.cause=code;self.store.save(manifest)
                except Busy:pass
            await c.recording(cid,fence=token,
                delivery='verified' if 'manifest' in locals() and manifest.verified else 'pending',
                cause=manifest.cause if 'manifest' in locals() and manifest.verified else code)
        finally:await c.release(cid,token)


async def run():
    os.umask(0o077);load_environment();load_dotenv('.env.rooms.local',override=True)
    if os.getenv('ANITA_SIP_ENABLED','false').lower()=='true':
        from anita.rooms.logging import install
        install()
    settings=RoomSettings.load();base=get_settings()
    control=Control(settings.database_url);history=HistoryPostgres(settings.database_url)
    transport=Transport(settings);runner=None;proxy_runner=None;supervisors={};publishing=None
    await control.open();await control.initialize();await history.open();await history.initialize()
    store=Store(base.recording_directory);service=RoomService(control,transport)
    stop=asyncio.Event();loop=asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM):loop.add_signal_handler(sig,stop.set)
    try:
        await cleanup_orphans(store)
        async with LangfuseMedia(base.langfuse_base_url,base.langfuse_public_key,base.langfuse_secret_key,media_origin=settings.media_origin) as media:
            publisher=Publisher(control,store,history,media)
            runner=web.AppRunner(application(control,transport,service,settings),access_log=None)
            await runner.setup();await web.TCPSite(runner,'127.0.0.1',int(os.getenv('ANITA_ROOMS_CONTROL_PORT','3005'))).start()
            if os.getenv('ANITA_SIP_PROXY_ENABLED','false').lower()=='true':
                from anita.rooms.sip_proxy import application as sip_proxy_application
                proxy_runner=web.AppRunner(sip_proxy_application(control,transport,settings),access_log=None)
                await proxy_runner.setup();await web.TCPSite(proxy_runner,'127.0.0.1',int(os.getenv('ANITA_SIP_PROXY_PORT','3006'))).start()
            async def reconcile_one(cid):
                try:
                    async with asyncio.timeout(25):await service.reconcile(cid)
                except Exception:pass
            async def publish_loop():
                while not stop.is_set():
                    try:items=await control.calls()
                    except Exception:items=[]
                    for item in items:
                        try:
                            async with asyncio.timeout(120):await publisher.process(str(item['call_id']))
                        except Exception:pass
                    try:await asyncio.wait_for(stop.wait(),2)
                    except TimeoutError:pass
            publishing=asyncio.create_task(publish_loop())
            while not stop.is_set():
                try:items=await control.calls()
                except Exception:items=[]
                for item in items:
                    cid=str(item['call_id'])
                    previous=supervisors.get(cid)
                    if previous is None or previous.done():supervisors[cid]=asyncio.create_task(reconcile_one(cid))
                try:await asyncio.wait_for(stop.wait(),.5)
                except TimeoutError:pass
    finally:
        for task in (*supervisors.values(),publishing):
            if task:task.cancel()
        await asyncio.gather(*(t for t in (*supervisors.values(),publishing) if t),return_exceptions=True)
        if proxy_runner:await proxy_runner.cleanup()
        if runner:await runner.cleanup()
        await transport.close();await history.close();await control.close()

if __name__=='__main__':asyncio.run(run())
