"""Explicit recovery of our own PCM writer, never an assertion of completeness."""
import asyncio
import hashlib
import os
import stat

from .encoder import WAV_HEADER,inspect_wav,validate_pcm_header,wav_header
from .store import now,sync_directory
from .worker import file_task


AUDIO_FILES=('audio.wav','audio-original.wav','audio-original.tmp','audio-recovery.tmp','original.ogg','original.tmp','normalized.tmp.wav')


def remove_local_audio(store,rid):
    for name in AUDIO_FILES:
        store.path(rid,name).unlink(missing_ok=True)
    sync_directory(store.directory(rid))


def private_pcm(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or not 44<info.st_size<=100*1024**2+44:
            raise ValueError('invalid_recovery_file')
        file=os.fdopen(fd,'rb');fd=None
        try: validate_pcm_header(file.read(WAV_HEADER))
        except BaseException: file.close();raise
        file.seek(0)
        return file,info.st_size
    finally:
        if fd is not None: os.close(fd)


def digest_file(file):
    file.seek(0);digest=hashlib.sha256()
    while block:=file.read(65536): digest.update(block)
    file.seek(0)
    return digest.hexdigest()


def copy_bytes(source,target,count):
    while count:
        block=source.read(min(count,65536))
        if not block: raise ValueError('recovery_source_changed')
        target.write(block);count-=len(block)


def recover_file(store,manifest):
    """Killable, bounded IO. Backup precedes replace; retry checks both hashes.

    Deterministic temporary names are private and included in local purge. A
    killed attempt can leave one, but cannot replace the original backup.
    """
    rid=manifest.recording_id
    path=store.path(rid,'audio.wav');backup=store.path(rid,'audio-original.wav')
    temporary=store.path(rid,'audio-recovery.tmp');backup_tmp=store.path(rid,'audio-original.tmp')
    with private_pcm(path)[0] as current:
        current_hash=digest_file(current)
        if not backup.exists():
            try:
                backup_tmp.unlink(missing_ok=True)
                fd=os.open(backup_tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'wb') as target:
                    copy_bytes(current,target,os.fstat(current.fileno()).st_size)
                    target.flush();os.fsync(target.fileno())
                os.replace(backup_tmp,backup);sync_directory(backup.parent)
            finally: backup_tmp.unlink(missing_ok=True)
    try:
        original,size=private_pcm(backup)
        with original:
            original_hash=digest_file(original)
            length=(size-WAV_HEADER)//4*4
            if not length: raise ValueError('audio_empty')
            temporary.unlink(missing_ok=True)
            fd=os.open(temporary,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w+b') as target:
                wav_header(target,length)
                original.seek(WAV_HEADER)
                copy_bytes(original,target,length)
                target.flush();os.fsync(target.fileno())
        result=inspect_wav(temporary)
        if current_hash not in (original_hash,result['sha256']):
            raise ValueError('recovery_backup_mismatch')
        os.replace(temporary,path);sync_directory(path.parent)
        return result
    finally: temporary.unlink(missing_ok=True)


async def recover_pcm(store,rid,repository,*,max_spool=1024**3,min_free=512*1024**2):
    from .processor import Processor
    with store.lock(),store.lock(rid):
        manifest=store.load(rid)
        if store.tombstoned(rid) or manifest.local_purged or manifest.deletion!='none':
            raise ValueError('recording_cancelled')
        if manifest.capture not in ('failed','partial','unknown') or manifest.cause!='encoder_failed':
            raise ValueError('encoder_failure_required')
        if manifest.media_id or manifest.verified or manifest.delivery in ('uploaded','published','verified'):
            raise ValueError('recording_already_delivered')
        if manifest.encoder_pid:
            try: os.kill(manifest.encoder_pid,0)
            except ProcessLookupError: pass
            else: raise ValueError('encoder_still_active')
        async with asyncio.timeout(15):
            await Processor(store,repository,None).identity(manifest)
            size=store.path(rid,'audio.wav').stat().st_size
            if store.check_capacity(max_spool,min_free)<2*size:
                raise ValueError('recovery_capacity')
            result=await file_task('recover_pcm',store.root,manifest,timeout=10)
            if store.tombstoned(rid): raise ValueError('recording_cancelled')
            for key,value in result.items(): setattr(manifest,key,value)
            manifest.capture='partial'  # Even a valid WAV cannot prove lost tail.
            manifest.ended_at=manifest.ended_at or now()
            manifest.delivery='pending';manifest.delivery_error='none'
            manifest.attempts=0;manifest.next_attempt=0;manifest.lease_until=0
            await file_task('save',store.root,manifest,timeout=2)
        return manifest
