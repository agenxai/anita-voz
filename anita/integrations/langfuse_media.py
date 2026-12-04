"""Public media REST API and a dedicated, typed post-close OTLP SPAN.

Does not relax the normal exporter. No arbitrary attributes/report are accepted.
Signed URLs live only in the current stack and never reach manifests or logs.
"""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import time
from urllib.parse import urlsplit

import aiohttp
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import KeyValue, AnyValue

from anita.recordings.store import hex_id


class MediaError(RuntimeError):
    def __init__(self,code):
        self.code=code
        super().__init__(code)


def token(media_id):
    if not re.fullmatch('[A-Za-z0-9_-]{1,128}',media_id): raise MediaError('invalid_media_id')
    return '@@@langfuseMedia:type=audio/wav|id='+media_id+'|source=file@@@'


def recording_payload(manifest,*,removed=False,started=None,user_id=None):
    """Construct fresh protobuf with a fixed schema, no input from general metadata."""
    manifest.validate()
    request=ExportTraceServiceRequest()
    span=request.resource_spans.add().scope_spans.add().spans.add()
    span.trace_id=bytes.fromhex(manifest.trace_id)
    span.span_id=bytes.fromhex(manifest.observation_id)
    span.parent_span_id=bytes.fromhex(manifest.parent_span_id)
    span.name='anita.recording'
    span.kind=1
    span.start_time_unix_nano=int((manifest.delivery_started_at or started or time.time())*1e9)
    span.end_time_unix_nano=max(span.start_time_unix_nano,int((manifest.delivery_ended_at or time.time())*1e9))
    attrs={
        'langfuse.observation.type':'span','langfuse.session.id':manifest.conversation_id,
        'anita.conversation_id':manifest.conversation_id,
        'langfuse.observation.output':json.dumps({'recording':'removed'} if removed else {'recording':token(manifest.media_id)},separators=(',',':')),
        'langfuse.observation.metadata':json.dumps({
            # Override Langfuse 4.90's catch-all attribute mirror (contains user.id).
            'attributes':{},
            'recording_id':manifest.recording_id,'capture':manifest.capture,
            'cause':manifest.cause,'capture_started_at':manifest.started_at,'capture_ended_at':manifest.ended_at,
            'duration_seconds':manifest.duration,'channels':{'0':'user','1':'anita'},
            'sample_rate':manifest.sample_rate,'size_bytes':manifest.size,'sha256':manifest.sha256,
            'source':manifest.source,'original_private_audio':True,'acoustic_coverage':'not_certified',
            'interruptions':manifest.interruptions,'removed':removed},separators=(',',':')),
    }
    from anita.phone import normalize_phone
    user_id=normalize_phone(user_id)
    if user_id: attrs['user.id']=user_id
    for key,value in attrs.items():
        span.attributes.append(KeyValue(key=key,value=AnyValue(string_value=value)))
    return request.SerializeToString()


class LangfuseMedia:
    def __init__(self,base_url,public_key,secret_key,*,media_origin='http://localhost:9090',request_timeout=15):
        self.base=base_url.rstrip('/')
        self.auth=aiohttp.BasicAuth(public_key,secret_key)
        self.origin=media_origin.rstrip('/')
        self.timeout=request_timeout
        self.client=None

    async def __aenter__(self):
        self.client=aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout,connect=3,sock_read=10),trust_env=False)
        return self

    async def __aexit__(self,*args):
        await self.client.close()

    def validate_url(self,url):
        actual=urlsplit(url);expected=urlsplit(self.origin)
        if (actual.scheme,actual.netloc)!=(expected.scheme,expected.netloc) or actual.username or actual.password or actual.fragment:
            raise MediaError('media_origin_rejected')
        if actual.scheme not in ('http','https'):
            raise MediaError('media_origin_rejected')
        return url

    async def request(self,method,path,**kwargs):
        try:
            async with self.client.request(method,self.base+'/api/public/'+path,auth=self.auth,
                    allow_redirects=False,**kwargs) as response:
                if response.status==404: raise MediaError('not_found')
                if response.status not in (200,201,202,204,207): raise MediaError('api_rejected')
                chunks=[];size=0
                async for chunk in response.content.iter_chunked(65536):
                    size+=len(chunk)
                    if size>2*1024*1024: raise MediaError('api_response_limit')
                    chunks.append(chunk)
                data=b''.join(chunks)
                return json.loads(data) if data else {}
        except MediaError: raise
        except Exception: raise MediaError('api_unavailable') from None

    async def trace(self,manifest):
        # v2 is Langfuse's real-time read path; legacy traces can lag ten minutes.
        result=await self.request('GET','v2/observations',params={
            'traceId':manifest.trace_id,'name':'anita.conversation','limit':'1000','fields':'core,basic'})
        roots=[o for o in result.get('data',[]) if o.get('id')==manifest.parent_span_id]
        if not roots: raise MediaError('missing_trace')
        root=roots[0]
        if root.get('sessionId')!=manifest.conversation_id or root.get('traceId')!=manifest.trace_id:
            raise MediaError('trace_identity_mismatch')
        return root

    async def upload_url(self,manifest):
        digest=base64.b64encode(bytes.fromhex(manifest.sha256)).decode()
        result=await self.request('POST','media',json={
            'traceId':manifest.trace_id,'observationId':manifest.observation_id,'contentType':manifest.mime,
            'contentLength':manifest.size,'sha256Hash':digest,'field':'output'})
        media_id=result.get('mediaId','')
        token(media_id)
        expected=digest.replace('+','-').replace('/','_')[:22]
        if media_id!=expected: raise MediaError('media_hash_identity_mismatch')
        if result.get('uploadUrl'): self.validate_url(result['uploadUrl'])
        return result

    async def put(self,url,path,manifest):
        self.validate_url(url)
        from anita.recordings.transfer import put_file
        try:
            if not await put_file(url,path,manifest,self.timeout): raise MediaError('upload_rejected')
        except MediaError: raise
        except Exception: raise MediaError('upload_unavailable') from None

    async def confirm(self,manifest):
        await self.request('PATCH','media/'+manifest.media_id,json={
            'uploadedAt':datetime.now(timezone.utc).isoformat(),'uploadHttpStatus':200,'uploadTimeMs':0})

    async def verify_media(self,manifest):
        result=await self.request('GET','media/'+manifest.media_id)
        if result.get('contentLength')!=manifest.size or result.get('contentType')!=manifest.mime:
            raise MediaError('media_metadata_mismatch')
        url=self.validate_url(result.get('url',''))
        digest=hashlib.sha256();total=0
        try:
            async with self.client.get(url,allow_redirects=False) as response:
                if response.status!=200: raise MediaError('download_rejected')
                async for data in response.content.iter_chunked(65536):
                    total+=len(data)
                    if total>manifest.size: raise MediaError('download_size_mismatch')
                    digest.update(data)
        except MediaError: raise
        except Exception: raise MediaError('download_unavailable') from None
        if total!=manifest.size or digest.hexdigest()!=manifest.sha256:
            raise MediaError('download_hash_mismatch')

    async def publish(self,manifest,*,removed=False,started=None,user_id=None):
        payload=recording_payload(manifest,removed=removed,started=started,user_id=user_id)
        # This endpoint is deliberately independent of the normal runtime registration.
        try:
            async with self.client.post(self.base+'/api/public/otel/v1/traces',auth=self.auth,data=payload,
                    headers={'Content-Type':'application/x-protobuf','x-langfuse-ingestion-version':'4'},allow_redirects=False) as response:
                if response.status not in (200,202,204): raise MediaError('publication_rejected')
                await response.content.read(65536)
        except MediaError: raise
        except Exception: raise MediaError('publication_unavailable') from None

    async def verify_observation(self,manifest,*,removed=False,user_id=None):
        response=await self.request('GET','v2/observations',params={
            'traceId':manifest.trace_id,'name':'anita.recording','limit':'1000','fields':'core,basic,io'})
        result=next((o for o in response.get('data',[]) if o.get('id')==manifest.observation_id),{})
        expected={'recording':'removed'} if removed else {'recording':token(manifest.media_id)}
        if result.get('id')!=manifest.observation_id or result.get('traceId')!=manifest.trace_id or result.get('parentObservationId')!=manifest.parent_span_id or result.get('type')!='SPAN' or result.get('name')!='anita.recording':
            raise MediaError('observation_not_verified')
        from anita.phone import normalize_phone
        expected_user=normalize_phone(user_id)
        actual_user=result.get('userId')
        if ((user_id not in (None,'') and expected_user is None) or
            (actual_user not in (None,'') if expected_user is None else actual_user!=expected_user)):
            raise MediaError('observation_user_mismatch')
        output=result.get('output')
        if isinstance(output,str):
            try: output=json.loads(output)
            except ValueError: pass
        if output!=expected: raise MediaError('observation_not_verified')
        return result
