"""Inspect/retry durable room control without opening audio or repeating CRM."""
import argparse
import asyncio
import json
import os
from dotenv import load_dotenv
from anita.config import load_environment,get_settings
from anita.rooms.config import RoomSettings
from anita.rooms.repository import Control
from anita.rooms.api import public
from anita.recordings.store import Store,RoomManifest


async def retry_recording(store,rid):
    manifest=store.load(rid)
    if not isinstance(manifest,RoomManifest):raise ValueError('room_recording_required')
    settings=RoomSettings.load();control=Control(settings.database_url)
    try:
        await control.open();await control.initialize()
        row=await control.get(manifest.call_id)
        if not row or str(row['recording_id'])!=rid or row['cancelled'] or row['tombstone'] or store.tombstoned(rid):raise ValueError('recording_cancelled')
        if manifest.verified:return
        with store.lock(rid):
            if not await control.retry(manifest.call_id,rid):raise ValueError('recording_busy_or_cancelled')
            manifest.attempts=0;manifest.processing_attempts=0;manifest.next_attempt=0;manifest.next_processing_attempt=0
            manifest.delivery='pending';store.save(manifest)
    finally:await control.close()


async def run(args):
    load_environment();load_dotenv('.env.rooms.local',override=True)
    settings=RoomSettings.load();control=Control(settings.database_url)
    try:
        await control.open();await control.initialize()
        if args.command=='reintentar':
            await retry_recording(Store(get_settings().recording_directory),args.id);print('Reintento durable preparado; el servicio continuo lo retomará.');return
        if args.command=='ver':rows=[await control.get(args.id)]
        else:
            async with control.pool.connection() as conn:
                rows=await (await conn.execute('SELECT call_id FROM anita_rooms.web_calls ORDER BY created_at DESC LIMIT 100')).fetchall()
            rows=[await control.get(str(r['call_id'])) for r in rows]
        print(json.dumps([public(row) for row in rows if row],indent=2))
    finally:await control.close()


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['listar','ver','reintentar']);parser.add_argument('id',nargs='?');args=parser.parse_args()
    if args.command!='listar' and not args.id:parser.error('id required')
    try:asyncio.run(run(args))
    except Exception:parser.exit(1,'Operación no completada; estados conservados, sin exponer credenciales.\n')

if __name__=='__main__':main()
