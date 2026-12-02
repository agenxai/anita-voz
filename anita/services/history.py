"""Escritor acotado; callbacks solo encolan. Recuperar nunca ejecuta herramientas."""
import asyncio
import logging
import random
import time
import os
from pathlib import Path
import socket
from uuid import uuid4

from anita.history.models import HistoryEvent, loss_reasons
from anita.integrations.history_journal import HistoryJournal, JournalBusy

logger = logging.getLogger(__name__)


async def disk_call(function, *args):
    """No soltar lock mientras un hilo fsync sigue trabajando tras cancelación."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        except BaseException:
            pass
        raise

ASR_LIMIT = 'sdk_asr_failure_not_fully_observable'


class HistoryRecorder:
    def __init__(self, repository, directory, *, conversation_id=None, queue_limit=1000,
                 max_bytes=100*1024*1024, drain_timeout=10, heartbeat_seconds=15, on_failure=None):
        if queue_limit < 1 or max_bytes < 1 or drain_timeout <= 0 or heartbeat_seconds <= 0:
            raise ValueError("history_limits_must_be_positive")
        self.repository = repository
        self.directory = directory
        self._explicit_id = conversation_id is not None
        self.conversation_id = conversation_id or str(uuid4())
        self.queue = asyncio.Queue(queue_limit)
        self.max_bytes = max_bytes
        self.drain_timeout = drain_timeout
        self.heartbeat_seconds = heartbeat_seconds
        self.on_failure = on_failure
        self.seq = 0
        self.failed = False
        self.closed = False
        self.journal = None
        self.pending = []
        self.owner = {'host':socket.gethostname(),'pid':os.getpid(),'instance':str(uuid4())}
        self._worker = None
        self._heartbeat = None
        self._seen = set()
        self._close_task = None
        self._final_capture = None
        self.capture_reasons = set()
        self._retry_at = 0.0
        self._backoff = 1.0

    async def start(self, metadata):
        if self._explicit_id:
            try:
                existing=await self.repository.get(self.conversation_id)
            except Exception:
                raise RuntimeError('history_conversation_id_unverified') from None
            if existing is not None:
                raise RuntimeError('history_conversation_id_reused')
        # Claim the journal synchronously within its worker thread, checking for
        # reuse under the lock before anything can compact historical events.
        def claim():
            journal=HistoryJournal(self.directory,self.conversation_id,self.max_bytes)
            if journal.path.stat().st_size or journal.checkpoint.exists():
                journal.close()
                raise RuntimeError('history_conversation_id_reused')
            return journal
        claim_task=asyncio.create_task(asyncio.to_thread(claim))
        try:
            self.journal=await asyncio.shield(claim_task)
        except asyncio.CancelledError:
            try:
                self.journal=await claim_task
            except Exception:
                pass
            if self.journal:
                await disk_call(self.journal.close)
            raise
        try:
            self._worker=asyncio.create_task(self._run())
            self.emit('started',{'metadata':metadata,'owner':self.owner})
            await self.queue.join()
            if self.failed:
                raise RuntimeError('history_storage_unavailable')
            self._heartbeat=asyncio.create_task(self._beat())
            return self
        except BaseException:
            await self.close(reason='startup_storage_failed',gaps={'startup_storage_failed'})
            raise

    def emit(self, kind, payload, source_key=None):
        if self.closed:
            return False
        if source_key and source_key in self._seen:
            return True
        self.seq += 1
        event = HistoryEvent.create(self.conversation_id,self.seq,kind,payload,source_key)
        self.capture_reasons.update(loss_reasons(event.payload))
        try:
            self.queue.put_nowait(event)
            if source_key:
                self._seen.add(source_key)
            return True
        except asyncio.QueueFull:
            self._fail('history_queue_full')
            return False

    def _fail(self, code):
        if self.failed:
            return
        self.failed = True
        logger.error('%s conversation_id=%s',code,self.conversation_id)
        if self.on_failure:
            self.on_failure()

    async def _sync(self):
        while self.pending:
            event = self.pending[0]
            await self.repository.apply(event)
            await disk_call(self.journal.ack,event.received_seq)
            self.pending.pop(0)
        # Compact only once all durable events have an acknowledged DB commit.
        await disk_call(self.journal.compact)

    async def _run(self):
        while True:
            event = await self.queue.get()
            try:
                if event is None:
                    return
                try:
                    await disk_call(self.journal.append,event)
                    self.pending.append(event)
                except (OSError, ValueError):
                    # A surviving DB can still preserve the event; losing the fallback
                    # nevertheless closes conversation so further loss is bounded.
                    self._fail('history_journal_unavailable')
                    try:
                        await self.repository.apply(event)
                    except Exception:
                        pass
                    continue
                try:
                    if event.kind == 'finished' or time.monotonic() >= self._retry_at:
                        await self._sync()
                        self._backoff = 1.0
                except Exception as error:
                    from anita.integrations.history_postgres import HistoryMigrationError
                    if isinstance(error,HistoryMigrationError):
                        self.capture_reasons.add('history_migration_failed')
                        self._fail('history_migration_failed')
                    self._retry_at = time.monotonic() + random.uniform(self._backoff/2,self._backoff)
                    self._backoff = min(30,self._backoff*2)
                    # Durable journal remains authoritative while DB unavailable.
                    logger.warning('history_database_pending conversation_id=%s',self.conversation_id)
            finally:
                self.queue.task_done()

    async def _beat(self):
        while True:
            await asyncio.sleep(self.heartbeat_seconds)
            self.emit('heartbeat',{'owner':self.owner})

    async def close(self, *, reason='session_ended', gaps=(), report_available=False):
        if self._close_task is None:
            self.closed=True
            self._close_task=asyncio.create_task(self._finish(reason,gaps,report_available))
        try:
            await asyncio.shield(self._close_task)
        except asyncio.CancelledError:
            # A second close can await the same task; cancellation never releases
            # ownership ahead of the ongoing writer or disk operation.
            try:
                await asyncio.shield(self._close_task)
            except Exception:
                pass
            raise

    @property
    def finalized_capture(self):
        # Exact effective final payload, including a drain-timeout replacement.
        from copy import deepcopy
        return deepcopy(self._final_capture)

    def _final_event(self, reason, gaps, report_available):
        reasons=set(gaps) | self.capture_reasons | {ASR_LIMIT}
        if self.failed: reasons.add('storage_capture_failed')
        self.seq+=1
        event=HistoryEvent.create(self.conversation_id,self.seq,'finished',{
            'reason':reason,'lifecycle':'failed' if self.failed or 'drain_timeout' in reasons else 'closed',
            'capture':'partial' if reasons-{ASR_LIMIT} else 'unknown',
            'reasons':sorted(reasons),'report_available':report_available})
        self._final_capture=event.payload
        return event

    async def _finish(self, reason, gaps, report_available):
        timed_out=False
        if self._heartbeat:
            self._heartbeat.cancel()
        try:
            final=self._final_event(reason,gaps,report_available)
            async def drain():
                await self.queue.put(final)
                await self.queue.join()
            try:
                await asyncio.wait_for(drain(),self.drain_timeout)
            except asyncio.TimeoutError:
                timed_out=True
                logger.error('history_drain_timeout conversation_id=%s',self.conversation_id)
        finally:
            try:
                if self._worker:
                    self._worker.cancel()
                    try:
                        await self._worker
                    except asyncio.CancelledError:
                        pass
                if timed_out and self.journal:
                    # Writer and its disk thread are fully stopped before this
                    # append; queued volatile events are explicitly a known gap.
                    marker=self._final_event(reason,set(gaps)|{'drain_timeout'},report_available)
                    try:
                        await disk_call(self.journal.append,marker)
                    except OSError:
                        self._fail('history_final_marker_unavailable')
            finally:
                if self.journal:
                    await disk_call(self.journal.close)


async def recover(repository, directory, *, conversation_ids=None):
    result = {'recovered':0,'busy':0,'truncated':0,'corrupt':0,'unknown_owner':0}
    from anita.integrations.history_journal import JournalCorrupt
    for path in sorted(Path(directory).glob('*.jsonl')):
        cid = path.stem
        if conversation_ids is not None and cid not in conversation_ids:
            continue
        try:
            journal = HistoryJournal(directory,cid)
        except JournalBusy:
            result['busy'] += 1
            continue
        try:
            try:
                events,truncated = journal.read()
            except JournalCorrupt:
                result['corrupt'] += 1
                if await repository.get(cid):
                    await repository.mark_orphan(cid,truncated=True)
                continue
            for event in events:
                await repository.apply(event)
                journal.ack(event.received_seq)
            row = await repository.get(cid)
            if row and row['lifecycle']=='active':
                owner = row['owner']
                dead = False
                if owner.get('host')==socket.gethostname() and isinstance(owner.get('pid'),int):
                    try:
                        os.kill(owner['pid'],0)
                    except ProcessLookupError:
                        dead = True
                    except PermissionError:
                        pass
                if not dead:
                    result['unknown_owner'] += 1
                await repository.mark_orphan(cid,verified_dead=dead,truncated=truncated)
            if truncated:
                if row and row['lifecycle']!='active':
                    await repository.mark_orphan(cid,truncated=True)
                result['truncated'] += 1
                # Preserve evidence and do not append onto a cut line.
            else:
                journal.compact()
            result['recovered'] += len(events)
        finally:
            journal.close()
    return result
