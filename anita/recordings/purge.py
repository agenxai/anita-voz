"""Tombstones first. Remote deletion requires an explicit quiescent maintenance window."""
import asyncio
from .store import Busy
from .worker import file_task
from anita.integrations.langfuse_media import MediaError
from botocore.exceptions import ClientError


async def purge(store,rid,media,*,catalog=None,s3=None,maintenance=False,repository=None):
    # A busy worker sees this durable cancellation before its next publication.
    store.tombstone(rid)
    try:
        with store.lock(rid):
            manifest=store.load(rid);manifest.delivery='cancelled';manifest.deletion='pending'
            await file_task('save',store.root,manifest,timeout=2)
            try:
                if manifest.media_id:
                    if not maintenance or catalog is None or s3 is None:
                        raise MediaError('quiescent_maintenance_required')
                    if repository is None: raise MediaError('history_identity_missing')
                    from .processor import Processor
                    await Processor(store,repository,media).identity(manifest)
                    root=await media.trace(manifest)
                    from anita.phone import normalize_phone
                    user_id=normalize_phone((root or {}).get('userId'))
                    user_kwargs={'user_id':user_id} if user_id else {}
                    await media.publish(manifest,removed=True,**user_kwargs)
                    for attempt in range(5):
                        try:
                            await media.verify_observation(manifest,removed=True,**user_kwargs);break
                        except MediaError:
                            if attempt==4: raise
                            await asyncio.sleep(.5)
                    references=await catalog.unlink_own(manifest,store.path(rid,'association-backup.json'))
                    if references['other_refs']:
                        manifest.deletion='shared_retained'
                    else:
                        # Reset public upload status before S3 deletion. Future uploads
                        # of the same hash must receive a URL rather than a stale success.
                        await media.request('PATCH','media/'+manifest.media_id,json={
                            'uploadedAt':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),
                            'uploadHttpStatus':410,'uploadHttpError':'recording_purged'})
                        s3.delete_object(Bucket=references['bucket'],Key=references['key'])
                        try: s3.head_object(Bucket=references['bucket'],Key=references['key'])
                        except ClientError as error:
                            if error.response['ResponseMetadata']['HTTPStatusCode']!=404: raise
                        else: raise MediaError('remote_delete_not_verified')
                        manifest.deletion='verified'
                else:
                    manifest.deletion='verified'
                from .recovery import remove_local_audio
                remove_local_audio(store,rid)
                manifest.local_purged=True
                manifest.delivery_error='none'
            except Exception as error:
                manifest.deletion='failed'
                manifest.delivery_error=error.code if isinstance(error,MediaError) else 'purge_failed'
            finally:
                await file_task('save',store.root,manifest,timeout=2)
            return manifest
    except Busy: return None
