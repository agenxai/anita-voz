"""Explicit pinned-4.90 maintenance only. Agent/runtime never import this adapter.

The only mutation is deleting OUR exact output observation_media association,
with private durable backup and schema/image/identity checks. All media/trace/
dataset records and every other association remain untouched.
"""
import asyncio
import base64
import json
import re

from anita.integrations.langfuse_media import MediaError
from anita.recordings.store import atomic_json

WEB_IMAGE='docker.langfuse.com/langfuse/langfuse:4.90.0@sha256:7b150f23485628efa27701aaa7e27448abaa5a955137ca53172816e839dd2f10'
COLUMNS={
 'media':{'id','sha_256_hash','project_id','created_at','updated_at','uploaded_at','upload_http_status','upload_http_error','bucket_path','bucket_name','content_type','content_length'},
 'observation_media':{'id','project_id','created_at','updated_at','media_id','trace_id','observation_id','field','origin'},
 'trace_media':{'id','project_id','created_at','updated_at','media_id','trace_id','field','origin'},
 'dataset_item_media':{'id','project_id','created_at','updated_at','media_id','dataset_id','dataset_item_id','dataset_item_valid_from','field','json_path','reference_string'},
}


class DockerMediaCatalog:
    def __init__(self,container,project_id,*,web_container=None):
        if not re.fullmatch('[a-zA-Z0-9_-]{1,100}',container) or not re.fullmatch('[a-zA-Z0-9_-]{1,100}',project_id):
            raise ValueError('invalid_maintenance_target')
        self.container=container;self.project=project_id
        self.web_container=web_container or container.replace('-postgres-1','-langfuse-web-1')
        if not re.fullmatch('[a-zA-Z0-9_-]{1,100}',self.web_container): raise ValueError('invalid_maintenance_target')
        self.preflight_complete=False

    async def command(self,arguments,data=None):
        process=await asyncio.create_subprocess_exec(*arguments,
            stdin=asyncio.subprocess.PIPE if data else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(5): output,_=await process.communicate(data)
            if process.returncode!=0 or len(output)>32768: raise MediaError('catalog_unavailable')
            return output.decode()
        except MediaError: raise
        except Exception: raise MediaError('catalog_unavailable') from None
        finally:
            if process.returncode is None:
                process.kill();await process.wait()

    async def query(self,sql,parameters=None):
        arguments=['docker','exec','-i',self.container,'psql','-U','langfuse','-d','langfuse','-qtA','-v','ON_ERROR_STOP=1']
        for key,value in (parameters or {}).items():
            arguments.extend(['-v',key+'='+str(value)])
        output=await self.command(arguments,sql.encode())
        lines=[line for line in output.splitlines() if line.startswith(('{','['))]
        if len(lines)!=1: raise MediaError('catalog_result_invalid')
        try: return json.loads(lines[0])
        except ValueError: raise MediaError('catalog_result_invalid') from None

    async def preflight(self):
        image=(await self.command(['docker','inspect','--format','{{.Config.Image}}',self.web_container])).strip()
        if image!=WEB_IMAGE: raise MediaError('maintenance_version_unsupported')
        schema=await self.query("""BEGIN READ ONLY; SET LOCAL statement_timeout='3000ms';
SELECT coalesce(json_object_agg(table_name,columns),'{}') FROM
 (SELECT table_name,json_agg(column_name ORDER BY column_name) AS columns
 FROM information_schema.columns WHERE table_schema='public'
 AND table_name IN ('media','observation_media','trace_media','dataset_item_media') GROUP BY table_name) s;
ROLLBACK;""")
        if {name:set(values) for name,values in schema.items()}!=COLUMNS:
            raise MediaError('maintenance_schema_unsupported')
        self.preflight_complete=True

    def parameters(self,manifest):
        manifest.validate()
        return {'project':self.project,'media':manifest.media_id,'oid':manifest.observation_id,'tid':manifest.trace_id,
            'hash':base64.b64encode(bytes.fromhex(manifest.sha256)).decode(),'size':manifest.size}

    async def references(self,manifest):
        if not self.preflight_complete: await self.preflight()
        if not manifest.media_id: return None
        result=await self.query("""BEGIN READ ONLY; SET LOCAL statement_timeout='3000ms';
SELECT json_build_object('bucket',m.bucket_name,'key',m.bucket_path,'size',m.content_length,
 'hash',m.sha_256_hash,'mime',m.content_type,
 'own',(SELECT coalesce(json_agg(to_jsonb(o)),'[]') FROM observation_media o WHERE o.project_id=m.project_id AND o.media_id=m.id
   AND o.observation_id=:'oid' AND o.trace_id=:'tid' AND o.field='output'),
 'other_refs',(SELECT count(*) FROM observation_media o WHERE o.project_id=m.project_id AND o.media_id=m.id
   AND NOT (o.observation_id=:'oid' AND o.trace_id=:'tid' AND o.field='output'))
 +(SELECT count(*) FROM trace_media t WHERE t.project_id=m.project_id AND t.media_id=m.id)
 +(SELECT count(*) FROM dataset_item_media d WHERE d.project_id=m.project_id AND d.media_id=m.id))
FROM media m WHERE m.id=:'media' AND m.project_id=:'project';
ROLLBACK;""",self.parameters(manifest))
        expected='media/'+self.project+'/'+manifest.media_id+'.wav'
        if result.get('bucket')!='langfuse' or result.get('key')!=expected or result.get('size')!=manifest.size or result.get('mime')!=manifest.mime or result.get('hash')!=self.parameters(manifest)['hash']:
            raise MediaError('catalog_identity_mismatch')
        if not isinstance(result.get('own'),list) or len(result['own'])>1:
            raise MediaError('catalog_association_ambiguous')
        return result

    async def unlink_own(self,manifest,backup_path):
        current=await self.references(manifest)
        if not current['own']:
            if backup_path.is_file() and not backup_path.is_symlink():
                backup=json.loads(backup_path.read_text())
                if backup.get('identity')==manifest.identity and backup.get('project')==self.project:
                    return current  # interrupted purge already removed precisely this association
            raise MediaError('catalog_own_association_missing')
        own=current['own'][0]
        if own.get('field')!='output' or own.get('project_id')!=self.project or own.get('media_id')!=manifest.media_id or own.get('trace_id')!=manifest.trace_id or own.get('observation_id')!=manifest.observation_id:
            raise MediaError('catalog_identity_mismatch')
        # Backup is durable BEFORE deleting. It has only IDs/timestamps/field/origin,
        # never the original audio or dialogue. Tombstones govern any future restore.
        atomic_json(backup_path,{'version':'4.90.0','identity':manifest.identity,'project':self.project,'association':own})
        result=await self.query("""BEGIN; SET LOCAL statement_timeout='3000ms';
LOCK TABLE observation_media IN SHARE ROW EXCLUSIVE MODE;
WITH removed AS (DELETE FROM observation_media o
 WHERE o.project_id=:'project' AND o.trace_id=:'tid' AND o.observation_id=:'oid' AND o.media_id=:'media' AND o.field='output'
 AND (SELECT count(*) FROM observation_media x WHERE x.project_id=:'project' AND x.trace_id=:'tid'
      AND x.observation_id=:'oid' AND x.media_id=:'media' AND x.field='output')=1
 AND EXISTS (SELECT 1 FROM media m WHERE m.id=:'media' AND m.project_id=:'project'
      AND m.sha_256_hash=:'hash' AND m.content_length=:'size'::bigint)
 RETURNING o.id)
 SELECT json_build_object('removed',count(*)) FROM removed;
COMMIT;""",self.parameters(manifest))
        if result.get('removed')!=1: raise MediaError('catalog_unlink_not_verified')
        after=await self.references(manifest)
        if after['own']: raise MediaError('catalog_unlink_not_verified')
        return after
