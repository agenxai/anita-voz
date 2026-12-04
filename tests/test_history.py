"""Contrato público, durabilidad, límites y recuperación sin proveedores/audio."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from uuid import uuid4
from unittest.mock import AsyncMock, patch

from livekit.agents import AgentSession
from livekit.agents.llm import ChatMessage, ChatContext, FunctionCall, FunctionCallOutput
from livekit.agents.voice.events import (ConversationItemAddedEvent, UserInputTranscribedEvent,
    ToolExecutionUpdatedEvent, ToolCallStarted, ToolCallEnded, FunctionToolsExecutedEvent,
    UserTranscriptionTimeoutEvent)
from anita.history.capture import SessionCapture
from anita.history.models import HistoryEvent, sanitize
from anita.integrations.history_journal import HistoryJournal, JournalBusy, JournalCorrupt
from anita.services.history import HistoryRecorder, recover, ASR_LIMIT, disk_call


class MemoryRepository:
    def __init__(self):
        self.events={}; self.rows={}; self.down=False; self.uncertain=False

    async def apply(self,event):
        if self.down:
            raise OSError('db_down')
        self.events.setdefault(event.event_id,event)
        row=self.rows.setdefault(event.conversation_id,{'lifecycle':'active','owner':{},'capture':'pending'})
        if event.kind=='started':row['owner']=event.payload['owner']
        if event.kind=='finished':row.update(event.payload)
        if self.uncertain:
            self.uncertain=False;raise OSError('commit_response_lost')

    async def get(self,cid):return self.rows.get(cid)
    async def mark_orphan(self,cid,**kwargs):self.rows[cid].update(kwargs)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.events=[]
        self.recorder=NS(emit=lambda kind,payload,source_key=None:self.events.append((kind,payload,source_key)))
        self.capture=SessionCapture(self.recorder)

    def test_real_public_session_events_and_late_transcript(self):
        loop=asyncio.new_event_loop()
        self.addCleanup(loop.close)
        session=AgentSession(loop=loop)
        self.capture.attach(session)
        session.emit('user_input_transcribed',UserInputTranscribedEvent(transcript='',is_final=False))
        self.assertFalse(self.capture.gaps)
        msg=ChatMessage(id='user-1',role='user',content=['hola'])
        session.emit('conversation_item_added',ConversationItemAddedEvent(item=msg))
        session.emit('user_input_transcribed',UserInputTranscribedEvent(transcript='hola corregido',is_final=True,item_id='user-1'))
        turns=[p for k,p,_ in self.events if k=='turn']
        self.assertEqual([p['item_id'] for p in turns],['user-1','user-1'])
        self.assertEqual(turns[-1]['text'],'hola corregido')
        self.capture.item(ChatMessage(id='assistant-1',role='assistant',content=['respuesta'],interrupted=True))
        self.assertTrue(self.events[-1][1]['interrupted'])
        self.assertEqual(self.events[-1][1]['playback'],'uncertain')

    def test_tool_lifecycle_errors_cancellation_and_unknown(self):
        call=FunctionCall(call_id='call-1',name='crear_empresa',arguments='{"nombre":"Finca"}')
        self.capture.on_tool(ToolExecutionUpdatedEvent(update=ToolCallStarted(function_call=call)))
        self.capture.on_tool(ToolExecutionUpdatedEvent(update=ToolCallEnded(id='call-1',call_id='call-1',status='cancelled')))
        self.capture.on_tools(FunctionToolsExecutedEvent(function_calls=[call],function_call_outputs=[FunctionCallOutput(call_id='call-1',name='crear_empresa',output='Resultado incierto: escritura puede haberse completado',is_error=True)]))
        self.assertTrue(all(p['tool_call_id']=='call-1' for _,p,_ in self.events))
        self.assertEqual(self.events[-1][1]['business_outcome'],'unknown')
        self.assertEqual(self.events[1][1]['status'],'cancelled')

    def test_asr_public_surface_cannot_certify_final(self):
        # Public final can represent a failed ASR stream's partial; no distinguishable flag.
        self.capture.on_transcript(UserInputTranscribedEvent(transcript='parcial',is_final=True,item_id='u'))
        self.assertNotIn('complete',str(self.events))
        self.capture.on_timeout(UserTranscriptionTimeoutEvent(speech_duration=1,vad_speech_started_at=1))
        self.assertIn('transcription_timeout',self.capture.gaps)

    def test_sanitize_secrets_raw_objects_and_limits(self):
        result=sanitize({'authorization':'Bearer SECRET','nested':{'api_key':'sentinel'},'text':'sk-123456789secret','frames':b'audio','long':'x'*33000,'object':object()})
        text=json.dumps(result)
        self.assertNotIn('sentinel',text);self.assertNotIn('sk-123456789secret',text)
        self.assertIn('[truncated]',text);self.assertIn('[unsupported]',text)


class JournalTests(unittest.TestCase):
    def test_lock_fsync_cut_tail_corruption_and_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            cid=str(uuid4());journal=HistoryJournal(directory,cid)
            event=HistoryEvent.create(cid,1,'state',{'state':'listening'})
            journal.append(event)
            with self.assertRaises(JournalBusy):HistoryJournal(directory,cid)
            journal.file.write(b'{"cut":');os.fsync(journal.file.fileno())
            events,truncated=journal.read();self.assertEqual(events,[event]);self.assertTrue(truncated)
            journal.close()
            path=Path(directory)/f'{cid}.jsonl';path.write_bytes(b'bad\n')
            journal=HistoryJournal(directory,cid)
            with self.assertRaises(JournalCorrupt):journal.read()
            journal.close()
            journal=HistoryJournal(directory,str(uuid4()),max_bytes=1)
            with self.assertRaises(OSError):journal.append(event)
            journal.close()


class RecorderTests(unittest.IsolatedAsyncioTestCase):
    async def test_db_outage_replay_commit_uncertain_and_duplicate_close(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();repo.down=True
            rec=HistoryRecorder(repo,directory)
            await rec.start({'channel':'console'})
            rec.emit('turn',{'item_id':'u','role':'user','text':'hola'},'turn:u')
            rec.emit('turn',{'item_id':'u','role':'user','text':'hola'},'turn:u')
            await rec.close();await rec.close()
            self.assertTrue((Path(directory)/f'{rec.conversation_id}.jsonl').stat().st_size)
            repo.down=False;repo.uncertain=True
            with self.assertRaises(OSError):await recover(repo,directory)
            await recover(repo,directory);count=len(repo.events)
            await recover(repo,directory);self.assertEqual(len(repo.events),count)
            self.assertEqual(count,3)
            self.assertEqual(repo.rows[rec.conversation_id]['capture'],'unknown')
            self.assertIn(ASR_LIMIT,repo.rows[rec.conversation_id]['reasons'])

    async def test_two_sessions_and_public_dedupe(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository()
            first=await HistoryRecorder(repo,directory).start({'channel':'console'})
            second=await HistoryRecorder(repo,directory).start({'channel':'livekit_room'})
            self.assertNotEqual(first.conversation_id,second.conversation_id)
            await first.close(gaps={'transcription_timeout'});await second.close()
            self.assertEqual(repo.rows[first.conversation_id]['capture'],'partial')
            self.assertEqual(repo.rows[second.conversation_id]['capture'],'unknown')

    async def test_saturation_and_disk_failure_close_signal(self):
        with tempfile.TemporaryDirectory() as directory:
            callback=[];repo=MemoryRepository()
            rec=await HistoryRecorder(repo,directory,queue_limit=1,on_failure=lambda:callback.append(True)).start({})
            rec.emit('state',{});self.assertFalse(rec.emit('state',{}));self.assertEqual(callback,[True])
            await rec.close()
            rec=await HistoryRecorder(repo,directory,on_failure=lambda:callback.append(True)).start({})
            with patch.object(rec.journal,'append',side_effect=OSError('diskfull')):
                rec.emit('state',{});await rec.queue.join()
            self.assertTrue(rec.failed);await rec.close()

    async def test_busy_recovery_does_not_touch_active_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();rec=await HistoryRecorder(repo,directory).start({})
            result=await recover(repo,directory);self.assertEqual(result['busy'],1)
            await rec.close()

    async def test_cancel_waits_for_inflight_disk_before_releasing(self):
        import threading
        started=threading.Event();release=threading.Event();finished=[]
        def write():
            started.set();release.wait(2);finished.append(True)
        task=asyncio.create_task(disk_call(write))
        await asyncio.to_thread(started.wait,1)
        task.cancel();await asyncio.sleep(.01);self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(finished,[True])

class ExportTests(unittest.TestCase):
    def test_export_preserves_ids_dates_and_warnings(self):
        from datetime import datetime,timezone
        from uuid import UUID
        from scripts.historial import markdown
        cid=uuid4();now=datetime.now(timezone.utc)
        row={'id':cid,'started_at':now,'lifecycle':'closed','capture':'unknown','storage':'synced',
             'warnings':['capture_unknown'],'turns':[{'source_item_id':'a','received_seq':1,'data':{'role':'assistant','text':'Hola','interrupted':True}}],
             'tools':[],'final':{'reasons':[ASR_LIMIT]}}
        result=sanitize(row)
        self.assertEqual(result['id'],str(cid));self.assertEqual(result['started_at'],str(now))
        text=markdown(row)
        self.assertIn('capture_unknown',text);self.assertIn('Hola',text);self.assertIn('True',text)


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_room_recovery_is_scoped_to_requested_conversation(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();wanted,other=str(uuid4()),str(uuid4())
            for cid in (wanted,other):
                journal=HistoryJournal(directory,cid)
                journal.append(HistoryEvent.create(cid,1,'started',{'owner':{'host':'another-host','pid':7}}))
                journal.close()
            await recover(repo,directory,conversation_ids={wanted})
            self.assertIn(wanted,repo.rows);self.assertNotIn(other,repo.rows)

    async def test_cut_tail_and_dead_owner_are_explicit(self):
        import socket
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();cid=str(uuid4())
            journal=HistoryJournal(directory,cid)
            journal.append(HistoryEvent.create(cid,1,'started',{'owner':{'host':socket.gethostname(),'pid':99999999}}))
            journal.close()
            with open(Path(directory)/f'{cid}.jsonl','ab') as stream:stream.write(b'{"cut":')
            result=await recover(repo,directory)
            self.assertEqual(result['truncated'],1)
            self.assertTrue(repo.rows[cid]['verified_dead']);self.assertTrue(repo.rows[cid]['truncated'])

    async def test_unknown_owner_not_declared_dead(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();cid=str(uuid4())
            journal=HistoryJournal(directory,cid)
            journal.append(HistoryEvent.create(cid,1,'started',{'owner':{'host':'another-host','pid':7}}));journal.close()
            result=await recover(repo,directory)
            self.assertEqual(result['unknown_owner'],1);self.assertFalse(repo.rows[cid]['verified_dead'])

class CLITests(unittest.IsolatedAsyncioTestCase):
    async def test_json_export_keeps_all_events_and_owner_permissions(self):
        from datetime import datetime,timezone
        from scripts.historial import parser,run
        cid=uuid4();now=datetime.now(timezone.utc)
        row={'id':cid,'started_at':now,'updated_at':now,'lifecycle':'closed','capture':'unknown','storage':'synced',
             'turns':[],'tools':[],'events':[{'received_seq':i} for i in range(250)],'final':{}}
        repo=NS(open=AsyncMock(),close=AsyncMock(),get=AsyncMock(return_value=row))
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'export.json'
            settings=NS(history_database_url='fake',history_directory=directory)
            args=parser().parse_args(['exportar',str(cid),'--formato','json','--salida',str(output)])
            with patch('scripts.historial.load_environment'),patch('scripts.historial.get_settings',return_value=settings),patch('scripts.historial.HistoryPostgres',return_value=repo):
                await run(args)
                with self.assertRaises(FileExistsError):await run(args)
            data=json.loads(output.read_text())
            self.assertEqual(data['id'],str(cid));self.assertEqual(len(data['events']),250)
            self.assertEqual(output.stat().st_mode & 0o777,0o600)

class ReviewRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_real_close_waits_for_cleanup_and_second_close(self):
        import threading
        started=threading.Event();release=threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();rec=await HistoryRecorder(repo,directory).start({})
            original=rec.journal.append
            def blocked(event):
                started.set();release.wait(2);original(event)
            with patch.object(rec.journal,'append',side_effect=blocked):
                close=asyncio.create_task(rec.close())
                await asyncio.to_thread(started.wait,1)
                close.cancel();await asyncio.sleep(.01)
                self.assertFalse(close.done())
                second=asyncio.create_task(rec.close())
                release.set()
                with self.assertRaises(asyncio.CancelledError):await close
                await second
            self.assertTrue(rec.journal.file.closed);self.assertTrue(rec._worker.done())
            journal=HistoryJournal(directory,rec.conversation_id);journal.close()

    async def test_failed_disk_thread_preserves_cancellation(self):
        import threading
        started=threading.Event();release=threading.Event()
        def failing():
            started.set();release.wait(2);raise OSError('simulated_write_failure')
        task=asyncio.create_task(disk_call(failing))
        await asyncio.to_thread(started.wait,1);task.cancel();release.set()
        with self.assertRaises(asyncio.CancelledError):await task

    async def test_timeout_writes_partial_marker_after_stopping_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();rec=await HistoryRecorder(repo,directory,drain_timeout=.02).start({})
            entered=asyncio.Event()
            async def hung(event):
                entered.set();await asyncio.Event().wait()
            repo.apply=hung
            rec.emit('state',{'state':'listening'})
            await entered.wait()
            rec.emit('turn',{'item_id':'queued','role':'user','text':'volatile'})
            await rec.close()
            journal=HistoryJournal(directory,rec.conversation_id)
            events,truncated=journal.read();journal.close()
            self.assertFalse(truncated)
            self.assertEqual(events[-1].kind,'finished')
            self.assertEqual(events[-1].payload['capture'],'partial')
            self.assertIn('drain_timeout',events[-1].payload['reasons'])
            self.assertEqual(rec.finalized_capture,events[-1].payload)
            copy=rec.finalized_capture;copy['reasons'].append('changed')
            self.assertNotIn('changed',rec.finalized_capture['reasons'])
            self.assertTrue(rec._worker.done())

    async def test_reused_journal_preserved_without_new_write_and_lock_released(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();cid=str(uuid4());journal=HistoryJournal(directory,cid)
            journal.append(HistoryEvent.create(cid,1,'state',{}));journal.close()
            path=Path(directory)/f'{cid}.jsonl';before=path.read_bytes()
            rec=HistoryRecorder(repo,directory,conversation_id=cid)
            with self.assertRaisesRegex(RuntimeError,'reused'):await rec.start({})
            self.assertEqual(before,path.read_bytes());self.assertFalse(repo.events)
            journal=HistoryJournal(directory,cid);journal.close()

    async def test_short_write_restores_confirmed_prefix_then_finalizes(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();repo.down=True
            rec=await HistoryRecorder(repo,directory).start({})
            original=rec.journal.file
            class ShortWriter:
                count=0
                def write(self,data):
                    self.count+=1
                    if self.count==1:return original.write(data[:10])
                    return original.write(data)
                def fileno(self):return original.fileno()
                def close(self):return original.close()
            rec.journal.file=ShortWriter()
            rec.emit('state',{});await rec.queue.join();await rec.close()
            journal=HistoryJournal(directory,rec.conversation_id);events,truncated=journal.read();journal.close()
            self.assertFalse(truncated);self.assertEqual([e.kind for e in events],['started','finished'])
            self.assertEqual(events[-1].payload['capture'],'partial')

    async def test_truncation_reasons_distinguish_secret_redaction(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=MemoryRepository();rec=await HistoryRecorder(repo,directory).start({})
            rec.emit('turn',{'item_id':'long','role':'user','text':'x'*33000})
            rec.emit('state',{'items':list(range(201)),'password':'redact'})
            await rec.close()
            reasons=repo.rows[rec.conversation_id]['reasons']
            self.assertIn('text_truncated',reasons);self.assertIn('collection_truncated',reasons)
            self.assertEqual(repo.rows[rec.conversation_id]['capture'],'partial')
            rec=await HistoryRecorder(repo,directory).start({})
            rec.emit('state',{'password':'redact'})
            await rec.close();self.assertEqual(repo.rows[rec.conversation_id]['capture'],'unknown')


class JournalValidationTests(unittest.TestCase):
    def test_reopen_restricts_existing_permissions_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            cid=str(uuid4());journal=HistoryJournal(directory,cid);journal.close()
            path=Path(directory)/f'{cid}.jsonl';path.chmod(0o644)
            temporary=Path(directory)/f'{cid}.ack.tmp';temporary.write_text('0');temporary.chmod(0o644)
            journal=HistoryJournal(directory,cid);journal.ack(1);journal.close()
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            self.assertEqual((Path(directory)/f'{cid}.ack').stat().st_mode&0o777,0o600)

    def test_contract_rejects_unsupported_records_without_altering_file(self):
        with tempfile.TemporaryDirectory() as directory:
            cid=str(uuid4());good=HistoryEvent.create(cid,1,'state',{}).to_dict()
            cases=[{**good,'schema_version':2},{**good,'payload':[]},{**good,'conversation_id':str(uuid4())},
                   {**good,'received_seq':'1'},{**good,'kind':'turn','payload':{'item_id':[]}}]
            for bad in cases:
                path=Path(directory)/f'{cid}.jsonl';raw=(json.dumps(bad)+'\n').encode();path.write_bytes(raw)
                journal=HistoryJournal(directory,cid)
                with self.assertRaises(JournalCorrupt):journal.read()
                journal.close();self.assertEqual(path.read_bytes(),raw)
            path.write_text(json.dumps(good)+'\n'+json.dumps(good)+'\n')
            journal=HistoryJournal(directory,cid)
            with self.assertRaises(JournalCorrupt):journal.read()
            journal.close()

class AssemblyLifecycleRegressionTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self,directory):
        from dataclasses import replace
        from anita.config import Settings
        from livekit.agents import AgentSession
        class Context:
            room=NS(name='no_devices',remote_participants={})
            def make_session_report(self):raise RuntimeError('report_unavailable')
        session=AgentSession()
        repo=MemoryRepository();repo.open=AsyncMock();repo.initialize=AsyncMock();repo.close=AsyncMock()
        settings=Settings('gpt-realtime-2.1','marin','fake','https://example.com','fake',history_database_url='fake',history_directory=directory,history_drain_timeout=.02)
        return Context(),session,repo,settings

    async def test_real_entrypoint_failure_closes_session_then_recorder_even_reconcile_fails(self):
        from anita.assistant import entrypoint,_histories
        from anita.history.capture import SessionCapture
        with tempfile.TemporaryDirectory() as directory:
            ctx,session,repo,settings=self.fixture(directory)
            events=[]
            async def close_session():
                events.append('session_closed')
                session.emit('close',NS(reason='normal_close'))
            with patch('anita.assistant.create_session',return_value=session),patch('anita.assistant.get_settings',return_value=settings),patch('anita.integrations.history_postgres.HistoryPostgres',return_value=repo),patch.object(session,'start',new=AsyncMock()),patch.object(session,'generate_reply',new=AsyncMock(side_effect=RuntimeError('greeting secret'))),patch.object(session,'aclose',new=close_session),patch.object(SessionCapture,'reconcile',side_effect=ValueError('bad_reconcile')):
                with self.assertRaisesRegex(RuntimeError,'greeting secret'):await entrypoint(ctx)
            self.assertEqual(events,['session_closed']);self.assertNotIn(ctx,_histories)
            self.assertEqual(repo.close.await_count,1)
            final=next(e for e in repo.events.values() if e.kind=='finished')
            self.assertEqual(final.payload['reason'],'greeting_failed')
            self.assertIn('final_reconciliation_failed',final.payload['reasons'])
            journal=HistoryJournal(directory,final.conversation_id);journal.close()

    async def test_prepare_failure_after_recorder_start_releases_journal_and_repository(self):
        from anita.assistant import prepare_history
        from anita.history.capture import SessionCapture
        with tempfile.TemporaryDirectory() as directory:
            ctx,session,repo,settings=self.fixture(directory)
            with patch('anita.assistant.get_settings',return_value=settings),patch('anita.integrations.history_postgres.HistoryPostgres',return_value=repo),patch.object(SessionCapture,'attach',side_effect=RuntimeError('attach_failure')):
                with self.assertRaisesRegex(RuntimeError,'attach_failure'):await prepare_history(ctx,session)
            repo.close.assert_awaited_once()
            final=next(e for e in repo.events.values() if e.kind=='finished')
            journal=HistoryJournal(directory,final.conversation_id);journal.close()

    async def test_prepare_cancelled_during_start_cleans_writer(self):
        from anita.assistant import prepare_history
        with tempfile.TemporaryDirectory() as directory:
            ctx,session,repo,settings=self.fixture(directory)
            entered=asyncio.Event()
            async def blocked(event):entered.set();await asyncio.Event().wait()
            repo.apply=blocked
            with patch('anita.assistant.get_settings',return_value=settings),patch('anita.integrations.history_postgres.HistoryPostgres',return_value=repo):
                task=asyncio.create_task(prepare_history(ctx,session));await entered.wait();task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
            repo.close.assert_awaited_once()
            files=list(Path(directory).glob('*.jsonl'));self.assertEqual(len(files),1)
            journal=HistoryJournal(directory,files[0].stem);events,_=journal.read();journal.close()
            self.assertEqual(events[-1].kind,'finished');self.assertIn('drain_timeout',events[-1].payload['reasons'])


class ObservabilityReferenceTests(unittest.TestCase):
    def test_local_link_is_available_offline_with_explicit_unverified_state(self):
        from scripts.historial import observability_reference
        row={'metadata':{'observability':{'project_id':'anita-dev','trace_id':'a'*32}}}
        settings=NS(langfuse_base_url='http://localhost:3000',langfuse_project_id='anita-dev')
        with patch('urllib.request.urlopen',side_effect=AssertionError('No network in history query')):
            observability_reference(row,settings)
        ref=row['metadata']['observability']
        self.assertEqual(ref['availability'],'unverified')
        self.assertEqual(ref['url'],'http://localhost:3000/project/anita-dev/traces/'+'a'*32)
        ref.update(ingestion_verified=True,verified_trace_id='a'*32)
        observability_reference(row,settings);self.assertEqual(ref['availability'],'verified')
        for base in ('https://public.example','http://[invalid','http://user:secret@localhost:3000','http://localhost:3000/path'):
            other={'metadata':{'observability':{'project_id':'anita-dev','trace_id':'a'*32}}}
            observability_reference(other,NS(langfuse_base_url=base,langfuse_project_id='anita-dev'))
            self.assertNotIn('url',other['metadata']['observability'])
