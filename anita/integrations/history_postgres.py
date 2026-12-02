"""PostgreSQL independiente: evento y proyección comparten commit e idempotencia."""
from pathlib import Path
import asyncio
import psycopg
from psycopg_pool import PoolTimeout
from anita.history.models import loss_reasons
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool


class HistoryMigrationError(RuntimeError):
    pass


def connectivity_error(error):
    return isinstance(error, (PoolTimeout, ConnectionError, TimeoutError)) or (
        isinstance(error, psycopg.OperationalError) and
        (error.sqlstate is None or error.sqlstate.startswith('08') or error.sqlstate in ('57P01','57P02','57P03')))


class HistoryPostgres:
    def __init__(self, dsn, timeout=2):
        self._initialized=False
        self._initialize_lock=asyncio.Lock()
        self.pool = AsyncConnectionPool(dsn, min_size=0, max_size=4, open=False,
                                        timeout=timeout, kwargs={'row_factory': dict_row,
                                        'connect_timeout': max(1, int(timeout)),
                                        'options': f'-c statement_timeout={int(timeout*1000)}'})

    async def open(self):
        await self.pool.open()
        async with self.pool.connection() as conn:
            await conn.execute('SELECT 1')

    async def close(self):
        await self.pool.close()

    async def initialize(self):
        if self._initialized:
            return
        async with self._initialize_lock:
            if self._initialized:
                return
            await self.migrate()

    async def migrate(self):
        try:
            sql=(Path(__file__).resolve().parents[2]/'migrations/001_history.sql').read_text()
            async with self.pool.connection() as conn:
                async with conn.transaction():
                    await conn.execute('SELECT pg_advisory_xact_lock(78245129)')
                    await conn.execute(sql)
        except Exception as error:
            if connectivity_error(error):
                raise
            raise HistoryMigrationError('history_migration_failed') from None
        self._initialized=True

    async def apply(self, event):
        await self.initialize()
        p, cid = event.payload, event.conversation_id
        async with self.pool.connection() as conn:
            async with conn.transaction():
                # Serialize purge/replay and the first event for this conversation.
                await conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (cid,))
                if await (await conn.execute('SELECT 1 FROM history_tombstones WHERE conversation_id=%s', (cid,))).fetchone():
                    return
                await conn.execute('INSERT INTO conversations(id,started_at) VALUES(%s,%s) ON CONFLICT DO NOTHING', (cid, event.received_at))
                row = await (await conn.execute('''INSERT INTO conversation_events(event_id,conversation_id,source_key,received_seq,received_at,kind,payload,schema_version)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING event_id''',
                    (event.event_id,cid,event.source_key,event.received_seq,event.received_at,event.kind,Jsonb(p),event.schema_version))).fetchone()
                if not row:
                    return
                if event.kind == 'started':
                    await conn.execute('UPDATE conversations SET metadata=%s,owner=%s WHERE id=%s', (Jsonb(p.get('metadata',{})),Jsonb(p.get('owner',{})),cid))
                elif event.kind == 'finished':
                    await self._capture_state(conn,cid,p,capture=p['capture'],lifecycle=p['lifecycle'])
                    await conn.execute("UPDATE tool_executions SET data=data || %s WHERE conversation_id=%s AND data->>'status'='running'",(Jsonb({'status':'incomplete','business_outcome':'unknown'}),cid))
                elif event.kind == 'turn':
                    await self._project(conn, 'conversation_turns', 'source_item_id', cid, p['item_id'], p, event.received_seq)
                elif event.kind == 'tool':
                    await self._project(conn, 'tool_executions', 'tool_call_id', cid, p['tool_call_id'], p, event.received_seq)
                elif event.kind == 'gap':
                    await self._capture_state(conn,cid,{'gap':p,'reasons':[p.get('reason','capture_gap')]},capture='partial')
                losses=loss_reasons(p)
                if losses:
                    await self._capture_state(conn,cid,{'reasons':sorted(losses)},capture='partial')
                await conn.execute("UPDATE conversations SET updated_at=now(),last_ack=greatest(last_ack,%s),storage='synced' WHERE id=%s", (event.received_seq,cid))

    async def _capture_state(self,conn,cid,values,*,capture,lifecycle=None):
        current=await (await conn.execute('SELECT capture,final,lifecycle FROM conversations WHERE id=%s FOR UPDATE',(cid,))).fetchone()
        reasons=set(current['final'].get('reasons',[]))|set(values.get('reasons',[]))
        merged={**current['final'],**values,'reasons':sorted(reasons)}
        capture='partial' if current['capture']=='partial' or capture=='partial' else capture
        merged['capture']=capture
        await conn.execute('UPDATE conversations SET capture=%s,final=%s,lifecycle=%s WHERE id=%s',
            (capture,Jsonb(merged),lifecycle or current['lifecycle'],cid))

    async def _project(self, conn, table, key, cid, item_id, payload, seq):
        # Names are constants supplied above, never operator input. Merge lifecycle phases.
        await conn.execute(f'''INSERT INTO {table}(conversation_id,{key},data,received_seq) VALUES(%s,%s,%s,%s)
            ON CONFLICT(conversation_id,{key}) DO UPDATE SET data={table}.data || EXCLUDED.data,
            received_seq=EXCLUDED.received_seq WHERE {table}.received_seq <= EXCLUDED.received_seq''', (cid,item_id,Jsonb(payload),seq))

    async def update_observability(self, conversation_id, diagnostic):
        # Optional metadata never changes capture/storage/lifecycle or the journal.
        async with self.pool.connection() as conn:
            await conn.execute("UPDATE conversations SET metadata=jsonb_set(metadata,'{observability}',%s,true) WHERE id=%s",
                               (Jsonb(diagnostic),conversation_id))

    async def list(self, limit=20, offset=0):
        async with self.pool.connection() as conn:
            return await (await conn.execute('SELECT * FROM conversations ORDER BY started_at DESC,id DESC LIMIT %s OFFSET %s', (limit,offset))).fetchall()

    async def get_recording_identity(self,cid):
        # Maintenance needs immutable IDs/lifecycle, never dialogue or tool content.
        async with self.pool.connection() as conn:
            return await (await conn.execute(
                'SELECT id,metadata,lifecycle FROM conversations WHERE id=%s',(cid,))).fetchone()

    async def get(self, cid):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                await conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                row=await (await conn.execute('SELECT * FROM conversations WHERE id=%s',(cid,))).fetchone()
                if row is None:
                    return None
                for table,name in [('conversation_turns','turns'),('tool_executions','tools'),('conversation_events','events')]:
                    row[name]=await (await conn.execute(f'SELECT * FROM {table} WHERE conversation_id=%s ORDER BY received_seq',(cid,))).fetchall()
                row['turns'].sort(key=lambda turn:(turn['data'].get('started_speaking_at') or turn['data'].get('occurred_at') or float('inf'),turn['received_seq']))
                return row

    async def mark_orphan(self,cid,verified_dead=False,truncated=False):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                await conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(cid,))
                row=await (await conn.execute('SELECT lifecycle FROM conversations WHERE id=%s FOR UPDATE',(cid,))).fetchone()
                if not row:
                    return
                reasons=[]
                values={}
                if row['lifecycle']=='active':
                    reasons.append('process_ended_without_report' if verified_dead else 'owner_not_verified')
                    values['unconfirmed_window']=True
                if truncated:
                    reasons.append('journal_recovery_gap')
                    values['journal_recovery_gap']=True
                values['reasons']=reasons
                await self._capture_state(conn,cid,values,capture='partial' if truncated else 'unknown',
                    lifecycle='abandoned' if verified_dead and row['lifecycle']=='active' else row['lifecycle'])
                if verified_dead:
                    await conn.execute("UPDATE tool_executions SET data=data || %s WHERE conversation_id=%s AND data->>'status'='running'",
                        (Jsonb({'status':'incomplete','business_outcome':'unknown'}),cid))

    async def purge(self, before):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                rows = await (await conn.execute("SELECT id FROM conversations WHERE started_at < %s AND lifecycle <> 'active' ORDER BY id", (before,))).fetchall()
                purged = []
                for row in rows:
                    cid = str(row['id'])
                    await conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (cid,))
                    current=await (await conn.execute("SELECT lifecycle FROM conversations WHERE id=%s FOR UPDATE",(cid,))).fetchone()
                    if not current or current['lifecycle']=='active':
                        continue
                    await conn.execute('INSERT INTO history_tombstones(conversation_id) VALUES(%s) ON CONFLICT DO NOTHING', (cid,))
                    await conn.execute('DELETE FROM conversations WHERE id=%s', (cid,))
                    purged.append(cid)
                return purged
