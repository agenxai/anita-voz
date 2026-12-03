"""Single-process recoverable upload. Capture never invokes this worker."""
import asyncio
import time

from .encoder import inspect_wav
from .store import Busy, now
from .worker import file_task
from anita.integrations.langfuse_media import MediaError


class Processor:
    def __init__(self,store,repository,media,*,deadline=120,max_attempts=5):
        self.store=store;self.repository=repository;self.media=media
        self.deadline=deadline;self.max_attempts=max_attempts

    async def save(self,manifest):
        await file_task('save',self.store.root,manifest,timeout=2)

    async def cancelled(self,manifest):
        if self.store.tombstoned(manifest.recording_id):
            manifest.delivery='cancelled';manifest.delivery_error='cancelled';await self.save(manifest)
            raise MediaError('cancelled')

    async def identity(self,manifest):
        reader=getattr(self.repository,'get_recording_identity',None) or self.repository.get
        row=await reader(manifest.conversation_id)
        if not row: raise MediaError('history_identity_missing')
        metadata=row.get('metadata',{})
        actual=metadata.get('recording',{})
        if any(actual.get(key)!=value for key,value in manifest.identity.items()) or metadata.get('observability',{}).get('trace_id')!=manifest.trace_id:
            raise MediaError('history_identity_mismatch')
        if row.get('lifecycle')=='active': raise MediaError('history_still_active')
        return row

    async def process(self,rid,*,retry=False):
        try:
            with self.store.lock(rid):
                manifest=self.store.load(rid)
                if self.store.tombstoned(rid):
                    manifest.delivery='cancelled';await self.save(manifest);return manifest
                if manifest.delivery=='verified' or manifest.local_purged: return manifest
                if retry:
                    manifest.attempts=0;manifest.next_attempt=0
                if manifest.attempts>=self.max_attempts or manifest.next_attempt>time.time(): return manifest
                manifest.attempts+=1
                manifest.delivery='uploading';manifest.lease_until=time.time()+self.deadline
                if not manifest.delivery_started_at: manifest.delivery_started_at=time.time()
                await self.save(manifest)
                try:
                    async with asyncio.timeout(self.deadline):
                        await self.identity(manifest)
                        path=self.store.path(rid,'audio.wav')
                        if not path.exists(): raise MediaError('audio_missing')
                        abrupt=manifest.capture=='recording'
                        if abrupt and manifest.encoder_pid:
                            import os
                            try: os.kill(manifest.encoder_pid,0)
                            except ProcessLookupError: pass
                            else: raise MediaError('encoder_still_active')
                        try: result=await file_task('inspect',self.store.root,manifest,repair=abrupt,timeout=5)
                        except (ValueError,OSError): raise MediaError('audio_invalid') from None
                        if not abrupt and manifest.sha256 and result['sha256']!=manifest.sha256:
                            raise MediaError('local_hash_mismatch')
                        for key,value in result.items(): setattr(manifest,key,value)
                        if abrupt:
                            manifest.capture='partial';manifest.cause='process_ended';manifest.ended_at=now()
                        if manifest.size<=44: raise MediaError('audio_empty')
                        await self.save(manifest)
                        await self.cancelled(manifest)
                        try: await self.media.trace(manifest)
                        except MediaError as error:
                            if error.code=='not_found': raise MediaError('missing_trace') from None
                            raise
                        result=await self.media.upload_url(manifest)
                        manifest.media_id=result['mediaId'];await self.save(manifest)
                        await self.cancelled(manifest)
                        if result.get('uploadUrl'):
                            await self.media.put(result['uploadUrl'],path,manifest)
                            await self.cancelled(manifest)
                            await self.media.confirm(manifest)
                        await self.media.verify_media(manifest)
                        manifest.delivery='uploaded';await self.save(manifest)
                        await self.cancelled(manifest)
                        # Verify original root again immediately before publishing.
                        root=await self.media.trace(manifest)
                        from anita.phone import normalize_phone
                        user_id=normalize_phone((root or {}).get('userId'))
                        if not manifest.delivery_ended_at:
                            manifest.delivery_ended_at=time.time()
                            await self.save(manifest)
                        await self.media.publish(manifest,**({'user_id':user_id} if user_id else {}))
                        manifest.delivery='published';await self.save(manifest)
                        await self.cancelled(manifest)
                        await self.media.verify_observation(manifest,**({'user_id':user_id} if user_id else {}))
                        manifest.delivery='verified';manifest.verified=True
                        manifest.delivery_error='none'
                except asyncio.CancelledError:
                    manifest.delivery='pending';manifest.delivery_error='attempt_cancelled';raise
                except Exception as error:
                    code=error.code if isinstance(error,MediaError) else ('attempt_timeout' if isinstance(error,TimeoutError) else 'attempt_failed')
                    if code=='cancelled': manifest.delivery='cancelled'
                    elif code=='missing_trace': manifest.delivery='missing_trace'
                    else: manifest.delivery='failed' if manifest.attempts>=self.max_attempts else 'pending'
                    # Capture cause remains a capture property; delivery diagnostics separate.
                    manifest.next_attempt=time.time()+min(3600,5*2**(manifest.attempts-1))
                    manifest.delivery_error=code
                finally:
                    manifest.lease_until=0
                    if self.store.tombstoned(rid): manifest.delivery='cancelled'
                    await self.save(manifest)
                return manifest
        except Busy:
            return None
