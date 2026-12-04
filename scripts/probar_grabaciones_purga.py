"""Isolated quiescent maintenance proof. Only SP-1 synthetic recordings are eligible."""
import argparse
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
from uuid import uuid4
import aiohttp

from scripts.probar_grabaciones_spike import INFRA,settings,s3_clients
from anita.integrations.langfuse_media import LangfuseMedia
from anita.integrations.langfuse_media import token
from anita.integrations.langfuse_maintenance import DockerMediaCatalog
from anita.recordings.purge import purge
from anita.recordings.store import Store,atomic_json
from anita.config import VERIFICATIONS_DIR
from anita.integrations.history_postgres import HistoryPostgres


async def run(args):
    config=settings();store=Store(INFRA/'recordings');manifest=store.load(args.recording_id)
    if manifest.source!='synthetic': raise ValueError('synthetic_only')
    source,destination=s3_clients()
    catalog=DockerMediaCatalog('anita-recordings-spike-postgres-1','anita-dev')
    async with LangfuseMedia(config.langfuse_base_url,config.langfuse_public_key,config.langfuse_secret_key,media_origin='http://localhost:18333') as media:
        await media.trace(manifest)
        original=store.path(manifest.recording_id,'audio.wav').read_bytes()
        response=await media.request('GET','media/'+manifest.media_id)
        previous_url=response['url']
        shared_fixture=None
        if args.add_shared_fixtures:
            if not args.shared: raise ValueError('shared_mode_required')
            other=next(m for m in store.list() if m.recording_id!=manifest.recording_id and m.trace_id!=manifest.trace_id and m.delivery=='verified' and not store.tombstoned(m.recording_id))
            shared=replace(manifest,conversation_id=other.conversation_id,trace_id=other.trace_id,
                parent_span_id=other.parent_span_id,observation_id=uuid4().hex[:16])
            await media.trace(shared);await media.upload_url(shared);await media.publish(shared)
            import base64
            name='recordings-shared-'+uuid4().hex
            dataset=await media.request('POST','v2/datasets',json={'name':name})
            item_id=str(uuid4())
            await media.request('POST','media',json={'datasetId':dataset['id'],'datasetItemId':item_id,
                'contentType':manifest.mime,'contentLength':manifest.size,
                'sha256Hash':base64.b64encode(bytes.fromhex(manifest.sha256)).decode(),'field':'input'})
            await media.request('POST','dataset-items',json={'datasetName':name,'id':item_id,
                'input':{'recording':token(manifest.media_id)}})
            shared_fixture={'trace_id':shared.trace_id,'observation_id':shared.observation_id,
                'dataset_id':dataset['id'],'dataset_item_id':item_id}
        references=await catalog.references(manifest)
        if bool(references['other_refs'])!=args.shared: raise ValueError('unexpected_fixture_sharing')
        repository=HistoryPostgres(os.environ['HISTORY_TEST_DATABASE_URL'])
        await repository.open()
        try:
            result=await purge(store,manifest.recording_id,media,catalog=catalog,s3=destination,maintenance=True,repository=repository)
        finally: await repository.close()
        await media.verify_observation(result,removed=True)
        async with aiohttp.ClientSession(trust_env=False) as http:
            async with http.get(previous_url) as response:
                old_status=response.status
        reupload=False
        if not args.shared:
            # Same hash, new own observation: PATCH410 must avoid stale uploadUrl=null.
            other=next(m for m in store.list() if m.recording_id!=result.recording_id and m.trace_id!=result.trace_id and m.delivery=='verified' and not store.tombstoned(m.recording_id))
            fresh=replace(result,conversation_id=other.conversation_id,trace_id=other.trace_id,
                parent_span_id=other.parent_span_id,observation_id=uuid4().hex[:16])
            await media.trace(fresh)
            request=await media.upload_url(fresh)
            if not request.get('uploadUrl'): raise ValueError('same_hash_not_recoverable')
            copy=VERIFICATIONS_DIR/'recordings-purge-reupload.wav'
            fd=os.open(copy,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
            with os.fdopen(fd,'wb') as file: file.write(original)
            await media.put(request['uploadUrl'],copy,fresh)
            await media.confirm(fresh);await media.verify_media(fresh)
            reupload=True
        after=await catalog.references(result)
        evidence={**result.identity,'source':'synthetic','deletion':result.deletion,'old_url_status':old_status,
            'own_association_absent':not after['own'],
            'shared_fixture':shared_fixture,
            'shared_refs':references['other_refs'],'same_hash_reupload_verified':reupload,
            'tombstone':store.tombstoned(result.recording_id),'local_absent':not store.path(result.recording_id,'audio.wav').exists(),
            'limits':['Media record metadata remains; only own exact output association removed','Writers externally quiescent; no atomic public purge API']}
        evidence['passed']=evidence['tombstone'] and evidence['local_absent'] and evidence['own_association_absent'] and ((args.shared and result.deletion=='shared_retained' and old_status==200) or (not args.shared and result.deletion=='verified' and old_status==404 and reupload))
        atomic_json(VERIFICATIONS_DIR/('recordings-purge-shared.json' if args.shared else 'recordings-purge-exclusive.json'),evidence)
        print(json.dumps(evidence))
        if not evidence['passed']: raise SystemExit(1)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('recording_id');parser.add_argument('--shared',action='store_true')
    parser.add_argument('--add-shared-fixtures',action='store_true')
    args=parser.parse_args();os.umask(0o077);asyncio.run(run(args))
if __name__=='__main__': main()
