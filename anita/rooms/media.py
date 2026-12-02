"""Terminable, bounded original custody and normalization; no event paths trusted."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import select
import time
from types import SimpleNamespace
from anita.recordings.store import Store,RoomManifest,sync_directory
from anita.integrations.s3_archive import client,object_hash
from anita.rooms.config import RoomSettings

MAX=100*1024*1024
DECODER_IMAGE='mwader/static-ffmpeg:7.1.1@sha256:11a44711684c0b9f754c047dcd64235b8b52deab251bd0e0a86f22faa160749c'


def decoder_names(rid):return ['anita-decode-'+rid+'-ffprobe','anita-decode-'+rid+'-ffmpeg']


def run_decoder(args,directory):
    """Linux cgroup enforces memory on macOS; no host credentials enter decoder."""
    directory=Path(directory).absolute();name='anita-decode-'+directory.name+'-'+args[0]
    # Deterministic name permits crash/restart cleanup, scoped to this opaque RID.
    subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
    converted=[]
    for arg in args[1:]:
        if str(arg).startswith(str(directory)+'/'):
            converted.append('/input.ogg' if Path(arg).name=='original.ogg' else '/output.wav')
        else:converted.append(str(arg))
    command=['docker','run','--name',name,'--network','none','--read-only','--memory','512m',
        '--memory-swap','512m','--cpus','1','--pids-limit','32','--cap-drop','ALL',
        '--security-opt','no-new-privileges','--user',str(os.getuid())+':'+str(os.getgid()),
        '--ulimit','fsize='+str(MAX+1024)+':'+str(MAX+1024),'--ulimit','cpu=50:50',
        '--mount','type=bind,src='+str(directory/'original.ogg')+',dst=/input.ogg,readonly']
    if args[0]=='ffmpeg':command+=['--mount','type=bind,src='+str(directory/'normalized.tmp.wav')+',dst=/output.wav']
    command+=['--entrypoint','/'+args[0],DECODER_IMAGE,*converted]
    proc=None;output=bytearray();deadline=time.monotonic()+(12 if args[0]=='ffprobe' else 50)
    try:
        proc=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        while True:
            if time.monotonic()>deadline:raise TimeoutError('decoder_timeout')
            if select.select([proc.stdout],[],[],.05)[0]:
                block=os.read(proc.stdout.fileno(),4096)
                if not block:break
                output.extend(block)
                if len(output)>8192:raise ValueError('decoder_output_limit')
            if proc.poll() is not None:break
        proc.wait(timeout=2)
        if proc.returncode:raise ValueError('decoder_failed')
        return SimpleNamespace(stdout=bytes(output),returncode=0)
    finally:
        subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        if proc:
            if proc.poll() is None:proc.kill()
            proc.wait(timeout=2)
            if proc.stdout:proc.stdout.close()


def copy_stream(source,destination,expected=None):
    digest=hashlib.sha256();size=0
    fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb') as out:
            while block:=source.read(65536):
                size+=len(block)
                if size>MAX:raise ValueError('original_oversize')
                out.write(block);digest.update(block)
            out.flush();os.fsync(out.fileno())
        if not size or (expected and size!=expected):raise ValueError('original_size_mismatch')
        return size,digest.hexdigest()
    except BaseException:
        Path(destination).unlink(missing_ok=True);raise


def original(store,manifest,settings,expected):
    if not isinstance(manifest,RoomManifest):raise ValueError('not_room_recording')
    target=store.path(manifest.recording_id,'original.ogg')
    temp=store.path(manifest.recording_id,'original.tmp');temp.unlink(missing_ok=True)
    s3=client(settings.s3_endpoint,settings.s3_key,settings.s3_secret)
    if store.tombstoned(manifest.recording_id):raise ValueError('cancelled')
    try:
        response=s3.get_object(Bucket=settings.bucket,Key=manifest.object_key)
    except Exception:
        # Only a registered, terminal, expected file may be adopted from native backup.
        if not expected:raise ValueError('backup_expected_size_missing') from None
        root=settings.directory.absolute()/'backup'
        backup=root/manifest.object_key
        for component in (*backup.parents,backup):
            if component.is_symlink():raise ValueError('backup_symlink')
        if not backup.is_file() or backup.stat().st_size!=expected:raise ValueError('original_unavailable')
        with backup.open('rb') as source:size,digest=copy_stream(source,temp,expected)
        if store.tombstoned(manifest.recording_id):temp.unlink(missing_ok=True);raise ValueError('cancelled')
        with temp.open('rb') as source:s3.put_object(Bucket=settings.bucket,Key=manifest.object_key,Body=source,ContentLength=size,ContentType='audio/ogg')
        if store.tombstoned(manifest.recording_id):
            s3.delete_object(Bucket=settings.bucket,Key=manifest.object_key)
            temp.unlink(missing_ok=True);raise ValueError('cancelled')
        if object_hash(s3,settings.bucket,manifest.object_key)!=(size,digest):raise ValueError('backup_copy_unverified')
    else:
        try:size,digest=copy_stream(response['Body'],temp,expected)
        finally:response['Body'].close()
    if store.tombstoned(manifest.recording_id):temp.unlink(missing_ok=True);raise ValueError('cancelled')
    os.replace(temp,target);sync_directory(target.parent)
    return size,digest


def normalize(store,manifest):
    original=store.path(manifest.recording_id,'original.ogg');temp=store.path(manifest.recording_id,'normalized.tmp.wav')
    target=store.path(manifest.recording_id,'audio.wav');temp.unlink(missing_ok=True)
    probe=run_decoder(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-show_entries','stream=codec_name,channels:format=duration','-of','json',str(original)],directory=original.parent)
    info=json.loads(probe.stdout)
    streams=info.get('streams',[])
    if len(streams)!=1 or streams[0].get('codec_name')!='opus' or streams[0].get('channels')!=2:raise ValueError('original_format_invalid')
    duration=float(info['format']['duration'])
    if not 0<duration<=(MAX-44)/64000:raise ValueError('recording_limit')
    # No network protocols, no stdin, fixed channels preserving layout, bounded output.
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
    run_decoder(['ffmpeg','-y','-nostdin','-v','error','-max_alloc','67108864','-protocol_whitelist','file,pipe',
        '-i',str(original),'-map','0:a:0','-map_metadata','-1','-bitexact','-ar','16000','-ac','2','-c:a','pcm_s16le','-fs',str(MAX),str(temp)],
        directory=original.parent)
    from anita.recordings.encoder import inspect_wav
    result=inspect_wav(temp)
    if result['size']>=MAX or abs(result['duration']-duration)>.2:raise ValueError('normalized_incomplete')
    if store.tombstoned(manifest.recording_id):temp.unlink(missing_ok=True);raise ValueError('cancelled')
    import array,wave
    active=[0,0]
    with wave.open(str(temp),'rb') as audio:
        while block:=audio.readframes(16000):
            samples=array.array('h',block)
            for channel in (0,1):active[channel]+=sum(abs(value)>300 for value in samples[channel::2])
    result.update(channel0_active_frames=active[0],channel1_active_frames=active[1])
    with temp.open('rb') as file:os.fsync(file.fileno())
    if store.tombstoned(manifest.recording_id):temp.unlink(missing_ok=True);raise ValueError('cancelled')
    os.replace(temp,target);sync_directory(target.parent)
    return result


def main():
    os.umask(0o077)
    settings=RoomSettings.load();store=Store(os.environ['ANITA_RECORDING_DIRECTORY'])
    manifest=store.load(sys.argv[1]);expected=int(sys.argv[2]) or None
    try:
        available=store.check_capacity(int(os.getenv('ANITA_ROOMS_SPOOL_BYTES',os.getenv('ANITA_RECORDING_SPOOL_BYTES',str(2*1024**3)))),int(os.getenv('ANITA_RECORDING_MIN_FREE_BYTES',str(1024**3))))
        if available<MAX*3:raise ValueError('spool_margin')
        size,digest=original(store,manifest,settings,expected)
        result=normalize(store,manifest)
        print(json.dumps({'original_size':size,'original_sha256':digest,**result}))
    except Exception as error:
        import re
        code=str(error) if isinstance(error,ValueError) and re.fullmatch('[a-z_]{1,64}',str(error)) else 'media_'+type(error).__name__.lower()
        print(json.dumps({'error':code}));sys.exit(1)

if __name__=='__main__':main()
