"""Integración opt-in con base exclusiva HISTORY_TEST_DATABASE_URL; sin proveedores."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
import tempfile
import unittest
from uuid import uuid4

from anita.history.models import HistoryEvent
from anita.integrations.history_postgres import HistoryPostgres
from anita.services.history import HistoryRecorder, recover


@unittest.skipUnless(os.getenv('HISTORY_TEST_DATABASE_URL'),'requiere PostgreSQL aislado')
class PostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.repo=HistoryPostgres(os.environ['HISTORY_TEST_DATABASE_URL'])
        await self.repo.open();await self.repo.migrate()
        self.cids=[]

    async def asyncTearDown(self):
        # Solo elimina los UUID ficticios creados por este caso, nunca tablas ni sesiones ajenas.
        async with self.repo.pool.connection() as conn:
            for cid in self.cids:
                await conn.execute('DELETE FROM conversations WHERE id=%s',(cid,))
                await conn.execute('DELETE FROM history_tombstones WHERE conversation_id=%s',(cid,))
        await self.repo.close()

    def event(self,cid,seq,kind,payload,key=None):
        return HistoryEvent.create(cid,seq,kind,payload,key)

    async def test_atomic_idempotent_late_turns_tools_and_reconnect(self):
        cid=str(uuid4());self.cids.append(cid)
        start=self.event(cid,1,'started',{'metadata':{'channel':'console'},'owner':{}})
        await self.repo.apply(start)
        turn=self.event(cid,2,'turn',{'item_id':'u','role':'user','text':'parcial'},'u:v1')
        await asyncio.gather(self.repo.apply(turn),self.repo.apply(turn))
        await self.repo.apply(self.event(cid,2,'turn',turn.payload,'u:v1'))
        await self.repo.apply(self.event(cid,3,'turn',{'item_id':'u','role':'user','text':'final tardío'},'u:v2'))
        await self.repo.apply(self.event(cid,4,'tool',{'tool_call_id':'c','name':'crear_persona','arguments':{'nombres':'Ficticia'},'status':'running','business_outcome':'unknown'}))
        await self.repo.apply(self.event(cid,5,'tool',{'tool_call_id':'c','status':'error','business_outcome':'unknown','result':'Resultado incierto'}))
        other=HistoryPostgres(os.environ['HISTORY_TEST_DATABASE_URL']);await other.open()
        try:
            row=await other.get(cid)
        finally:await other.close()
        self.assertEqual(len(row['events']),5);self.assertEqual(len(row['turns']),1)
        self.assertEqual(row['turns'][0]['data']['text'],'final tardío')
        self.assertEqual(row['tools'][0]['data']['arguments'],{'nombres':'Ficticia'})
        self.assertEqual(row['tools'][0]['data']['business_outcome'],'unknown')

    async def test_journal_replay_unknown_commit_tombstone_prevents_resurrection(self):
        with tempfile.TemporaryDirectory() as directory:
            cid=str(uuid4());self.cids.append(cid)
            from anita.integrations.history_journal import HistoryJournal
            events=[self.event(cid,1,'started',{'owner':{},'metadata':{}}),self.event(cid,2,'finished',{'lifecycle':'closed','capture':'unknown'})]
            j=HistoryJournal(directory,cid)
            for event in events:j.append(event)
            j.close()
            await self.repo.apply(events[0]) # commit applied, local ack missing
            await asyncio.gather(recover(self.repo,directory),recover(self.repo,directory))
            row=await self.repo.get(cid);self.assertEqual(len(row['events']),2)
            # Make only our fictitious row old; purga still rejects active rows.
            async with self.repo.pool.connection() as conn:
                await conn.execute("UPDATE conversations SET started_at='1900-01-01Z' WHERE id=%s",(cid,))
            purged=await self.repo.purge(datetime(1901,1,1,tzinfo=timezone.utc))
            self.assertIn(cid,purged)
            for event in events:await self.repo.apply(event)
            self.assertIsNone(await self.repo.get(cid))

    async def test_recorder_normal_close_and_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            first=await HistoryRecorder(self.repo,directory).start({'channel':'console'})
            second=await HistoryRecorder(self.repo,directory).start({'channel':'livekit_room'})
            self.cids.extend([first.conversation_id,second.conversation_id])
            first.emit('turn',{'item_id':'same','role':'assistant','text':'saludo A','interrupted':True})
            second.emit('turn',{'item_id':'same','role':'assistant','text':'saludo B'})
            await first.close(gaps={'sdk_error'},report_available=True);await second.close(report_available=True)
            a,b=await asyncio.gather(self.repo.get(first.conversation_id),self.repo.get(second.conversation_id))
            self.assertEqual(a['capture'],'partial');self.assertEqual(b['capture'],'unknown')
            self.assertEqual(a['turns'][0]['data']['text'],'saludo A')
            self.assertEqual(b['turns'][0]['data']['text'],'saludo B')

    async def test_speech_order_precedes_receive_order(self):
        cid=str(uuid4());self.cids.append(cid)
        await self.repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
        await self.repo.apply(self.event(cid,2,'turn',{'item_id':'a','role':'assistant','text':'respuesta','occurred_at':20.0}))
        await self.repo.apply(self.event(cid,3,'turn',{'item_id':'u','role':'user','text':'pregunta tardía','occurred_at':10.0,'started_speaking_at':9.0}))
        row=await self.repo.get(cid)
        self.assertEqual([x['source_item_id'] for x in row['turns']],['u','a'])
        self.assertEqual([x['received_seq'] for x in row['turns']],[3,2])

    async def test_failed_projection_rolls_back_event_and_active_is_not_purged(self):
        cid=str(uuid4());self.cids.append(cid)
        with self.assertRaises(KeyError):
            await self.repo.apply(self.event(cid,1,'turn',{'role':'user','text':'missing item ID'}))
        self.assertIsNone(await self.repo.get(cid))
        await self.repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
        async with self.repo.pool.connection() as conn:
            await conn.execute("UPDATE conversations SET started_at='1900-01-01Z' WHERE id=%s",(cid,))
        self.assertNotIn(cid,await self.repo.purge(datetime(1901,1,1,tzinfo=timezone.utc)))
        self.assertEqual((await self.repo.get(cid))['lifecycle'],'active')

    async def test_orphan_preserves_partial_reasons_and_tool_uncertainty(self):
        for dead,truncated in [(False,False),(True,False),(True,True)]:
            cid=str(uuid4());self.cids.append(cid)
            await self.repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
            await self.repo.apply(self.event(cid,2,'gap',{'reason':'known_asr_gap'}))
            await self.repo.apply(self.event(cid,3,'tool',{'tool_call_id':'running','status':'running','business_outcome':'unknown'}))
            await self.repo.mark_orphan(cid,verified_dead=dead,truncated=truncated)
            row=await self.repo.get(cid)
            self.assertEqual(row['capture'],'partial');self.assertIn('known_asr_gap',row['final']['reasons'])
            self.assertIn('process_ended_without_report' if dead else 'owner_not_verified',row['final']['reasons'])
            self.assertEqual(row['tools'][0]['data']['status'],'incomplete' if dead else 'running')
            if truncated:self.assertIn('journal_recovery_gap',row['final']['reasons'])
            await self.repo.apply(self.event(cid,4,'finished',{'lifecycle':'closed','capture':'unknown','reasons':['sdk_limit']}))
            row=await self.repo.get(cid);self.assertEqual(row['capture'],'partial')
            self.assertIn('known_asr_gap',row['final']['reasons'])

    async def test_snapshot_is_consistent_during_concurrent_commit(self):
        import psycopg
        from unittest.mock import patch
        cid=str(uuid4());self.cids.append(cid)
        await self.repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
        original=psycopg.AsyncConnection.execute
        committed=False
        async def interleaved(conn,query,params=None,**kwargs):
            nonlocal committed
            result=await original(conn,query,params,**kwargs)
            if query=='SELECT * FROM conversations WHERE id=%s' and not committed:
                committed=True
                await self.repo.apply(self.event(cid,2,'turn',{'item_id':'late','role':'user','text':'new commit'}))
            return result
        with patch.object(psycopg.AsyncConnection,'execute',new=interleaved):
            row=await self.repo.get(cid)
        self.assertTrue(committed);self.assertEqual(row['last_ack'],1)
        self.assertEqual(row['turns'],[]);self.assertEqual(len(row['events']),1)
        self.assertEqual(len((await self.repo.get(cid))['turns']),1)

    async def test_first_apply_initializes_once_after_initial_connectivity_failure(self):
        from unittest.mock import AsyncMock,patch
        from psycopg import OperationalError
        repo=HistoryPostgres(os.environ['HISTORY_TEST_DATABASE_URL']);await repo.open()
        try:
            with patch.object(repo,'migrate',side_effect=OperationalError('offline')):
                with self.assertRaises(OperationalError):await repo.initialize()
            cid=str(uuid4());self.cids.append(cid)
            with patch.object(repo,'migrate',wraps=repo.migrate) as migrate:
                await repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
                await repo.apply(self.event(cid,2,'state',{}))
                self.assertEqual(migrate.await_count,1)
        finally:await repo.close()

    async def test_truncation_marks_projection_partial_and_cli_purge_rejections_preserve_data(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from scripts.historial import parser,run
        from anita.integrations.history_journal import HistoryJournal
        cid=str(uuid4());self.cids.append(cid)
        await self.repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
        await self.repo.apply(self.event(cid,2,'turn',{'item_id':'long','role':'user','text':'x'*33000,'items':list(range(201))}))
        await self.repo.apply(self.event(cid,3,'finished',{'lifecycle':'closed','capture':'unknown','reasons':[]}))
        row=await self.repo.get(cid);self.assertEqual(row['capture'],'partial')
        self.assertIn('text_truncated',row['final']['reasons']);self.assertIn('collection_truncated',row['final']['reasons'])
        with tempfile.TemporaryDirectory() as directory:
            journal=HistoryJournal(directory,cid);journal.append(self.event(cid,4,'state',{}));journal.close()
            path=__import__('pathlib').Path(directory)/f'{cid}.jsonl';before=path.read_bytes()
            settings=SimpleNamespace(history_database_url=os.environ['HISTORY_TEST_DATABASE_URL'],history_directory=directory)
            for args in [['purgar','--antes-de','2100-01-01T00:00:00Z'],['purgar','--antes-de','2100-01-01T00:00:00-05:00','--confirmar'],['purgar','--antes-de','2100-01-01','--confirmar']]:
                with patch('scripts.historial.load_environment'),patch('scripts.historial.get_settings',return_value=settings):
                    with self.assertRaises(ValueError):await run(parser().parse_args(args))
                self.assertEqual(path.read_bytes(),before);self.assertIsNotNone(await self.repo.get(cid))

    async def test_lazy_initialization_creates_empty_schema_and_migration_errors_are_sanitized(self):
        from psycopg import sql
        from psycopg_pool import AsyncConnectionPool
        from unittest.mock import patch
        from pathlib import Path
        from anita.integrations.history_postgres import HistoryMigrationError
        schema='history_init_'+uuid4().hex
        async with self.repo.pool.connection() as conn:
            await conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        async def configure(conn):
            await conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
            await conn.commit()
        repo=HistoryPostgres(os.environ['HISTORY_TEST_DATABASE_URL'])
        repo.pool=AsyncConnectionPool(os.environ['HISTORY_TEST_DATABASE_URL'],open=False,min_size=0,max_size=2,configure=configure,kwargs={'row_factory':__import__('psycopg').rows.dict_row})
        try:
            await repo.open()
            cid=str(uuid4())
            with patch.object(repo,'migrate',wraps=repo.migrate) as migrate:
                await repo.apply(self.event(cid,1,'started',{'owner':{},'metadata':{}}))
                await repo.apply(self.event(cid,2,'state',{}))
                self.assertEqual(migrate.await_count,1)
            self.assertEqual(len((await repo.get(cid))['events']),2)
            with patch.object(Path,'read_text',return_value='THIS IS INVALID SQL WITH secret_sentinel'):
                with self.assertRaisesRegex(HistoryMigrationError,'^history_migration_failed$'):
                    await repo.migrate()
        finally:
            await repo.close()
            async with self.repo.pool.connection() as conn:
                await conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
