"""Journal fsync por evento, bloqueo POSIX y checkpoint atómico por conversación."""
import fcntl
import json
import os
from pathlib import Path

from anita.history.models import HistoryEvent, SCHEMA_VERSION
from uuid import UUID


class JournalBusy(RuntimeError):
    pass


class JournalCorrupt(RuntimeError):
    pass


class HistoryJournal:
    def __init__(self, directory, conversation_id, max_bytes=100*1024*1024):
        UUID(conversation_id)
        self.conversation_id = conversation_id
        self.poisoned = False
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.directory, 0o700)
        self.path = self.directory / f'{conversation_id}.jsonl'
        self.checkpoint = self.directory / f'{conversation_id}.ack'
        self.max_bytes = max_bytes
        self.lock = open(self.directory / f'{conversation_id}.lock', 'a+')
        os.chmod(self.lock.name, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            raise JournalBusy('history_owner_active') from None
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.fchmod(fd, 0o600)
        self.file = os.fdopen(fd, 'ab', buffering=0)
        self._sync_dir()

    def _sync_dir(self):
        fd = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def append(self, event):
        if self.poisoned:
            raise OSError('history_journal_poisoned')
        data = (json.dumps(event.to_dict(), ensure_ascii=False, allow_nan=False)+'\n').encode()
        if self.path.stat().st_size + len(data) > self.max_bytes:
            raise OSError('history_journal_limit')
        offset = self.path.stat().st_size
        try:
            if self.file.write(data) != len(data):
                raise OSError("history_journal_short_write")
            os.fsync(self.file.fileno())
        except OSError:
            # Restore the last confirmed prefix before any later append; if
            # rollback itself fails, never append to this poisoned tail again.
            try:
                os.ftruncate(self.file.fileno(), offset)
                os.fsync(self.file.fileno())
            except OSError:
                self.poisoned = True
            raise

    def read(self):
        raw = self.path.read_bytes()
        events = []
        truncated = bool(raw and not raw.endswith(b'\n'))
        lines = raw.splitlines(keepends=True)
        for index, line in enumerate(lines):
            if index == len(lines)-1 and truncated:
                break
            try:
                record = json.loads(line)
                event = HistoryEvent(**record)
                allowed={'started','turn','tool','gap','state','heartbeat','finished','transcript','transcript_partial','transcript_unlinked','sdk_close','report'}
                if event.kind not in allowed:
                    raise ValueError('unsupported_event_kind')
                UUID(event.event_id)
                if (type(event.schema_version) is not int or event.schema_version != SCHEMA_VERSION or event.conversation_id != self.conversation_id
                        or not isinstance(event.payload, dict) or not isinstance(event.kind,str)
                        or not isinstance(event.source_key,str) or not event.source_key
                        or type(event.received_seq) is not int or event.received_seq <= 0
                        or (events and event.received_seq <= events[-1].received_seq)):
                    raise ValueError('invalid_event_contract')
                required={'turn':('item_id',),'tool':('tool_call_id',)}
                if event.kind in required and any(not isinstance(event.payload.get(k),str) or not event.payload[k] for k in required[event.kind]):
                    raise ValueError('invalid_event_payload')
                if event.kind=='turn' and (event.payload.get('role') not in ('user','assistant') or not isinstance(event.payload.get('text'),str)):
                    raise ValueError('invalid_turn_payload')
                if event.kind=='finished' and (event.payload.get('capture') not in ('pending','complete','partial','unknown') or event.payload.get('lifecycle') not in ('active','closed','failed','abandoned')):
                    raise ValueError('invalid_finished_payload')
                from datetime import datetime
                if datetime.fromisoformat(event.received_at).tzinfo is None:
                    raise ValueError('invalid_event_time')
                events.append(event)
            except (ValueError, TypeError, AttributeError):
                raise JournalCorrupt('history_journal_corrupt') from None
        return events, truncated

    def ack(self, seq):
        temporary = self.checkpoint.with_suffix('.ack.tmp')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(str(seq))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.checkpoint)
        self._sync_dir()

    def compact(self):
        """Solo bajo el lock y después de confirmar todos los eventos en DB."""
        self.file.close()
        fd = os.open(self.path, os.O_WRONLY | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        self.file = os.fdopen(fd, 'ab', buffering=0)
        os.fsync(self.file.fileno())
        self._sync_dir()

    def close(self):
        self.file.close()
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        self.lock.close()
