"""Inspect, recover and explicitly purge private recordings. Never opens sound devices."""
import argparse
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
from dotenv import dotenv_values

from anita.config import get_settings,load_environment
from anita.integrations.history_postgres import HistoryPostgres
from anita.integrations.langfuse_media import LangfuseMedia
from anita.integrations.langfuse_maintenance import DockerMediaCatalog
from anita.integrations.s3_archive import client
from anita.recordings.processor import Processor
from anita.recordings.recovery import recover_pcm,remove_local_audio
from anita.recordings.purge import purge
from anita.recordings.store import Store
from anita.recordings.worker import file_task


def summary(manifest):
    return {key:getattr(manifest,key) for key in ('recording_id','conversation_id','trace_id','observation_id',
        'capture','delivery','cause','delivery_error','size','duration','attempts','deletion','local_purged')}


async def run(args):
    load_environment();settings=get_settings()
    from dotenv import load_dotenv
    load_dotenv('.env.rooms.local',override=True)
    store=Store(args.directory or settings.recording_directory)
    if args.command=='listar':
        print(json.dumps([summary(m) for m in store.list()],indent=2));return
    if args.command=='ver':
        print(json.dumps(summary(store.load(args.recording_id)),indent=2));return
    if args.command=='cancelar':
        store.tombstone(args.recording_id)
        from anita.rooms.purge import cancel_room
        await cancel_room(store,args.recording_id)
        print('Cancelación durable registrada; cualquier trabajo activo la observará antes de publicar.');return
    if args.command=='purgar-local':
        if store.load(args.recording_id).schema_version==2:
            from anita.rooms.purge import cancel_room
            await cancel_room(store,args.recording_id)
        with store.lock(args.recording_id):
            manifest=store.load(args.recording_id)
            if not manifest.verified and not args.allow_only_copy:
                raise ValueError('only_local_copy_not_verified')
            remove_local_audio(store,manifest.recording_id)
            manifest.local_purged=True
            await file_task('save',store.root,manifest,timeout=2)
            print(json.dumps(summary(manifest)));return
    if args.command=='recuperar-pcm':
        repository=HistoryPostgres(settings.history_database_url)
        try:
            await repository.open()
            result=await recover_pcm(store,args.recording_id,repository,
                max_spool=settings.recording_spool_bytes,min_free=settings.recording_min_free_bytes)
            print(json.dumps(summary(result)));return
        finally: await repository.close()
    async with LangfuseMedia(settings.langfuse_base_url,settings.langfuse_public_key,
            settings.langfuse_secret_key,media_origin=args.media_origin) as media:
        if args.command=='purgar':
            from anita.rooms.purge import cancel_room
            await cancel_room(store,args.recording_id,remove_original=True)
            catalog=s3=None
            if args.writers_stopped and args.storage_env:
                if args.storage_env.is_symlink() or args.storage_env.stat().st_mode&0o077:
                    raise ValueError('credentials_not_private')
                env=dotenv_values(args.storage_env)
                s3=client(args.media_origin,env['LF_SEAWEED_ACCESS_KEY'],env['LF_SEAWEED_SECRET_KEY'])
                catalog=DockerMediaCatalog(args.postgres_container,settings.langfuse_project_id)
            repository=HistoryPostgres(settings.history_database_url)
            try:
                await repository.open();await repository.initialize()
                result=await purge(store,args.recording_id,media,catalog=catalog,s3=s3,
                    maintenance=args.writers_stopped,repository=repository)
            finally: await repository.close()
            print(json.dumps(summary(result)) if result else 'Grabación ocupada; tombstone creado, purga pendiente.');return
        repository=HistoryPostgres(settings.history_database_url)
        try:
            await repository.open();await repository.initialize()
            processor=Processor(store,repository,media)
            # At most five passes, one task at a time, no background daemon/thread.
            for iteration in range(args.passes):
                items=[store.load(args.recording_id)] if args.recording_id else list(store.list())
                for manifest in items:
                    if manifest.schema_version==2:
                        if args.command=='reintentar' and iteration==0:
                            from scripts.salas import retry_recording
                            await retry_recording(store,manifest.recording_id)
                        print(json.dumps(summary(manifest)),flush=True)
                        continue
                    result=await processor.process(manifest.recording_id,retry=args.command=='reintentar' and iteration==0)
                    if result: print(json.dumps(summary(result)),flush=True)
                if iteration+1<args.passes: await asyncio.sleep(5)
        finally: await repository.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['listar','ver','procesar','reintentar','cancelar','purgar-local','purgar','recuperar-pcm'])
    parser.add_argument('recording_id',nargs='?')
    parser.add_argument('--directory',type=Path)
    parser.add_argument('--media-origin',default='http://localhost:9090')
    parser.add_argument('--passes',type=int,choices=range(1,6),default=1)
    parser.add_argument('--allow-only-copy',action='store_true',help='Acknowledge deletion of the only unverified local copy')
    parser.add_argument('--writers-stopped',action='store_true',help='All Langfuse/recording emitters and queues are quiescent; no new references can appear')
    parser.add_argument('--storage-env',type=Path)
    parser.add_argument('--postgres-container',default='anita-langfuse-postgres-1')
    args=parser.parse_args();os.umask(0o077)
    if args.command not in ('listar','procesar') and not args.recording_id:
        parser.error('Este comando requiere recording_id.')
    try: asyncio.run(run(args))
    except (Exception,KeyboardInterrupt): parser.exit(1,'Operación no completada; revise estados/permisos/configuración. No se muestran URLs ni credenciales.\n')

if __name__=='__main__': main()
