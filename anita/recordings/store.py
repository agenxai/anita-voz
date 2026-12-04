"""Durable private manifests. Paths and identities are never taken from a report."""
from contextlib import contextmanager
from dataclasses import dataclass, asdict, field, fields
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
from uuid import UUID, uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def identifier(value):
    value = str(value)
    if str(UUID(value)) != value:
        raise ValueError('invalid_identifier')
    return value


def hex_id(value, length):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{%d}' % length, value) or int(value, 16) == 0:
        raise ValueError('invalid_trace_identity')
    return value


def private_directory(path):
    path = Path(path).absolute()
    # Do not follow symlinks at any component, including a configured root.
    for parent in (*reversed(path.parents), path):
        if parent.is_symlink():
            raise ValueError('symlink_not_allowed')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.stat().st_mode & 0o077:
        raise ValueError('directory_not_private')
    return path


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_json(path, value):
    temporary = path.with_name('.' + path.name + '.' + str(uuid4()) + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as file:
            json.dump(value, file, sort_keys=True, separators=(',', ':'))
            file.flush()
            os.fsync(file.fileno())
        if path.is_symlink():
            raise ValueError('symlink_not_allowed')
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass
class Manifest:
    recording_id: str
    conversation_id: str
    trace_id: str
    parent_span_id: str
    observation_id: str
    started_at: str = field(default_factory=now)
    ended_at: str | None = None
    schema_version: int = 1
    source: str = 'console'
    capture: str = 'recording'
    delivery: str = 'not_requested'
    cause: str = 'none'
    delivery_error: str = 'none'
    mime: str = 'audio/wav'
    channels: int = 2
    sample_rate: int = 16000
    size: int = 0
    sha256: str = ''
    duration: float = 0.0
    owner_pid: int = field(default_factory=os.getpid)
    encoder_pid: int = 0
    attempts: int = 0
    next_attempt: float = 0.0
    lease_until: float = 0.0
    media_id: str = ''
    verified: bool = False
    deletion: str = 'none'
    local_purged: bool = False
    interruptions: int = 0
    delivery_started_at: float = 0.0
    delivery_ended_at: float = 0.0

    def validate(self):
        identifier(self.recording_id); identifier(self.conversation_id)
        hex_id(self.trace_id, 32); hex_id(self.parent_span_id, 16); hex_id(self.observation_id, 16)
        if self.schema_version != 1 or self.source not in ('console', 'synthetic') or self.mime != 'audio/wav' or self.channels != 2 or self.sample_rate != 16000:
            raise ValueError('invalid_manifest')
        if self.capture not in ('recording','finalized','partial','missing','failed','unknown') or self.delivery not in ('not_requested','pending','uploading','uploaded','published','verified','failed','missing_trace','cancelled'):
            raise ValueError('invalid_manifest_state')
        if not re.fullmatch('[a-z_]{1,64}', self.cause) or not re.fullmatch('[a-z_]{1,64}', self.delivery_error) or self.deletion not in ('none','pending','verified','failed','shared_retained'):
            raise ValueError('invalid_manifest_diagnostic')
        if self.sha256 and not re.fullmatch('[0-9a-f]{64}', self.sha256):
            raise ValueError('invalid_hash')
        if self.media_id and not re.fullmatch('[A-Za-z0-9_-]{1,128}', self.media_id):
            raise ValueError('invalid_media_id')
        for value in (self.size,self.duration,self.attempts,self.next_attempt,self.lease_until,self.interruptions,self.delivery_started_at,self.delivery_ended_at,self.encoder_pid):
            if not isinstance(value,(int,float)) or not 0 <= value < 10**13:
                raise ValueError('invalid_manifest_number')
        datetime.fromisoformat(self.started_at)
        if self.ended_at: datetime.fromisoformat(self.ended_at)
        return self

    @property
    def identity(self):
        return {key:getattr(self,key) for key in ('recording_id','conversation_id','trace_id','parent_span_id','observation_id')}


@dataclass
class RoomManifest(Manifest):
    """Strict v2 provenance. Public media remains the same PCM contract as v1."""
    schema_version: int = 2
    source: str = 'livekit_room'
    call_id: str = ''
    room_name: str = ''
    user_identity: str = ''
    agent_identity: str = ''
    egress_id: str = ''
    object_key: str = ''
    original_sha256: str = ''
    original_size: int = 0
    original_mime: str = 'audio/ogg'
    transform: str = 'ffmpeg_pcm16_16000_stereo_v1'
    channel0_active_frames: int = 0
    channel1_active_frames: int = 0
    processing_attempts: int = 0
    next_processing_attempt: float = 0.0

    def validate(self):
        # Validate the complete v1 contract without widening its accepted sources.
        values={f.name:getattr(self,f.name) for f in fields(Manifest)}
        values.update(schema_version=1,source='synthetic')
        Manifest(**values).validate()
        identifier(self.call_id)
        if self.schema_version!=2 or self.source!='livekit_room' or self.original_mime!='audio/ogg' or self.transform!='ffmpeg_pcm16_16000_stereo_v1':
            raise ValueError('invalid_room_manifest')
        for value in (self.room_name,self.user_identity,self.agent_identity):
            if not re.fullmatch('[a-zA-Z0-9_-]{1,100}',value): raise ValueError('invalid_room_identity')
        if self.object_key!='rooms/'+self.call_id+'/'+self.recording_id+'/original.ogg': raise ValueError('invalid_original_key')
        if self.egress_id and not re.fullmatch('EG_[a-zA-Z0-9]{1,100}',self.egress_id): raise ValueError('invalid_egress_identity')
        if self.original_sha256 and not re.fullmatch('[0-9a-f]{64}',self.original_sha256): raise ValueError('invalid_original_hash')
        if not isinstance(self.original_size,int) or not 0<=self.original_size<=100*1024*1024: raise ValueError('invalid_original_size')
        for value in (self.channel0_active_frames,self.channel1_active_frames,self.processing_attempts,self.next_processing_attempt):
            if not isinstance(value,(int,float)) or not 0<=value<10**13:raise ValueError('invalid_room_manifest_number')
        return self


class Busy(RuntimeError):
    pass


class Store:
    def __init__(self, root):
        self.root = private_directory(root)

    def directory(self, rid):
        path = self.root / identifier(rid)
        if path.is_symlink(): raise ValueError('symlink_not_allowed')
        if path.exists() and (not path.is_dir() or path.stat().st_mode & 0o077):
            raise ValueError('directory_not_private')
        return path

    def create(self, cid, trace_id, parent_span_id, *, source='console'):
        rid = str(uuid4())
        directory = private_directory(self.directory(rid))
        manifest = Manifest(rid, identifier(cid), trace_id, parent_span_id, uuid4().hex[:16], source=source).validate()
        self.save(manifest)
        return manifest

    def path(self, rid, name):
        if name not in ('audio.wav','manifest.json','tombstone.json','lease.lock','association-backup.json','audio-original.wav','audio-original.tmp','audio-recovery.tmp','original.ogg','original.tmp','normalized.tmp.wav'):
            raise ValueError('invalid_spool_file')
        path = self.directory(rid) / name
        if path.is_symlink(): raise ValueError('symlink_not_allowed')
        return path

    def save(self, manifest):
        manifest.validate()
        atomic_json(self.path(manifest.recording_id,'manifest.json'),asdict(manifest))

    def load(self, rid):
        path=self.path(rid,'manifest.json')
        fd=os.open(path,os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as file:
            if os.fstat(file.fileno()).st_size > 8192 or os.fstat(file.fileno()).st_mode & 0o077:
                raise ValueError('invalid_manifest_file')
            data=json.load(file)
        model=RoomManifest if data.get('schema_version')==2 else Manifest
        if set(data) != {f.name for f in fields(model)}:
            raise ValueError('invalid_manifest_fields')
        manifest=model(**data).validate()
        if manifest.recording_id != rid: raise ValueError('invalid_manifest_identity')
        return manifest

    def list(self):
        for path in sorted(self.root.iterdir()):
            if path.name.startswith('.'): continue
            try:
                identifier(path.name)
                yield self.load(path.name)
            except (ValueError,OSError,TypeError):
                continue

    def tombstoned(self,rid):
        # Existence is sufficient: even malformed tombstones fail closed.
        return self.path(rid,'tombstone.json').exists()

    def tombstone(self,rid):
        atomic_json(self.path(rid,'tombstone.json'),{'recording_id':identifier(rid),'created_at':now()})

    @contextmanager
    def lock(self,rid=None):
        path = self.path(rid,'lease.lock') if rid else self.root / '.capture.lock'
        fd=os.open(path,os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,0o600)
        try:
            try: fcntl.flock(fd,fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise Busy('recording_busy') from None
            yield fd
        finally:
            os.close(fd)

    def check_capacity(self, max_spool, min_free):
        total=0
        for directory, folders, files in os.walk(self.root,followlinks=False):
            for name in files:
                path=Path(directory)/name
                if path.is_symlink(): raise ValueError('symlink_not_allowed')
                total += path.stat().st_size
        if total >= max_spool: raise ValueError('spool_full')
        if shutil.disk_usage(self.root).free < min_free: raise ValueError('disk_margin')
        return min(max_spool-total,shutil.disk_usage(self.root).free-min_free)
