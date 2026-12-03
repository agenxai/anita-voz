"""Durable intentions and fenced identities in a schema separate from history."""
from pathlib import Path
from uuid import uuid4
from anita.integrations.history_postgres import HistoryPostgres
from anita.recordings.store import identifier


class Control(HistoryPostgres):
    async def initialize(self):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                await conn.execute('SELECT pg_advisory_xact_lock(78245130)')
                for name in ('002_rooms.sql','003_sip.sql'):
                    await conn.execute((Path(__file__).resolve().parents[2]/'migrations'/name).read_text())

    async def create(self,owner,intent):
        identifier(intent)
        cid=str(uuid4()); room='anita-'+uuid4().hex; participant='operator-'+uuid4().hex
        async with self.pool.connection() as conn:
            await conn.execute('''INSERT INTO anita_rooms.web_calls(call_id,owner,intent,room_name,participant_identity)
                VALUES(%s,%s,%s,%s,%s) ON CONFLICT(owner,intent) DO NOTHING''',(cid,owner,intent,room,participant))
            return await (await conn.execute('SELECT * FROM anita_rooms.web_calls WHERE owner=%s AND intent=%s',(owner,intent))).fetchone()

    async def adopt_sip(self,identity,job_id,available,amount=5*100*1024**2):
        """Adopt + reserve + claim atomically; duplicate jobs never become owners.

        No lease stealing: after a crash reconciliation closes the original call;
        replay never starts another model/CRM session for the same transport.
        """
        cid=str(uuid4());token=str(uuid4())
        async with self.pool.connection() as conn:
            async with conn.transaction():
                await conn.execute('SELECT pg_advisory_xact_lock(78245131)')
                existing=await (await conn.execute('SELECT call_id FROM anita_rooms.web_calls WHERE transport_key=%s',(identity.transport_key,))).fetchone()
                if existing:return None
                used=await (await conn.execute("SELECT coalesce(sum(reservation_bytes),0) AS bytes FROM anita_rooms.web_calls WHERE state IN ('preparing','active','closing') OR call_id IN (SELECT call_id FROM anita_rooms.recording_jobs WHERE delivery NOT IN ('verified','cancelled','failed','missing_trace'))")).fetchone()
                admitted=available-used['bytes']>=amount
                return await (await conn.execute("""INSERT INTO anita_rooms.web_calls
                    (call_id,owner,intent,room_name,participant_identity,origin,transport_key,room_sid,dispatch_id,
                     room_intent,dispatch_intent,job_id,claim_token,reservation_bytes,state,cause)
                    VALUES(%s,%s,%s,%s,%s,'sip',%s,%s,%s,true,true,%s,%s,%s,%s,%s) RETURNING *""",
                    (cid,'sip-'+identity.transport_key,cid,identity.room_name,identity.participant_identity,
                     identity.transport_key,identity.room_sid,identity.dispatch_id,job_id,token,
                     amount if admitted else 0,'preparing' if admitted else 'closing',
                     'none' if admitted else 'spool_capacity'))).fetchone()

    async def get(self,cid,owner=None):
        identifier(str(cid))
        async with self.pool.connection() as conn:
            return await (await conn.execute('SELECT c.*,j.capture,j.delivery,j.cause AS recording_cause,j.egress_id,j.object_key,j.start_intent,j.terminal_status,j.expected_size,j.cancelled FROM anita_rooms.web_calls c LEFT JOIN anita_rooms.recording_jobs j USING(call_id) WHERE c.call_id=%s AND (%s::text IS NULL OR c.owner=%s)',(cid,owner,owner))).fetchone()

    async def calls(self):
        async with self.pool.connection() as conn:
            return await (await conn.execute("SELECT call_id FROM anita_rooms.web_calls WHERE state NOT IN ('closed','failed','abandoned') OR updated_at>now()-interval '2 minutes' OR call_id IN (SELECT call_id FROM anita_rooms.recording_jobs WHERE delivery NOT IN ('verified','cancelled','failed','missing_trace')) ORDER BY created_at")).fetchall()

    async def patch(self,cid,**values):
        allowed={'state','cause','room_sid','dispatch_id','room_intent','dispatch_intent','agent_identity','last_present','agent_last_present'}
        if not values or set(values)-allowed: raise ValueError('control_fields_invalid')
        async with self.pool.connection() as conn:
            guard=" AND state NOT IN ('closing','closed','failed','abandoned') AND NOT tombstone" if values.get('state') in ('preparing','active') else ''
            await conn.execute('UPDATE anita_rooms.web_calls SET '+','.join(k+'=%s' for k in values)+',updated_at=now() WHERE call_id=%s'+guard,(*values.values(),cid))

    async def claim(self,cid,job_id,room):
        token=str(uuid4())
        async with self.pool.connection() as conn:
            return await (await conn.execute("UPDATE anita_rooms.web_calls SET job_id=%s,claim_token=%s,updated_at=now() WHERE call_id=%s AND room_name=%s AND origin='web' AND job_id IS NULL AND state='preparing' AND reservation_bytes>0 AND NOT tombstone RETURNING *",(job_id,token,cid,room))).fetchone()

    async def reserve(self,cid,available,amount=3*100*1024**2):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                await conn.execute('SELECT pg_advisory_xact_lock(78245131)')
                used=await (await conn.execute("SELECT coalesce(sum(reservation_bytes),0) AS bytes FROM anita_rooms.web_calls WHERE call_id<>%s AND (state IN ('preparing','active','closing') OR call_id IN (SELECT call_id FROM anita_rooms.recording_jobs WHERE delivery NOT IN ('verified','cancelled','failed','missing_trace')))",(cid,))).fetchone()
                if available-used['bytes']<amount:return False
                return bool(await (await conn.execute("UPDATE anita_rooms.web_calls SET reservation_bytes=%s WHERE call_id=%s AND state='preparing' AND NOT tombstone RETURNING call_id",(amount,cid))).fetchone())

    async def bind(self,cid,claim,manifest,agent):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                row=await (await conn.execute("UPDATE anita_rooms.web_calls SET conversation_id=%s,trace_id=%s,recording_id=%s,agent_identity=%s,updated_at=now() WHERE call_id=%s AND claim_token=%s AND state='preparing' AND NOT tombstone RETURNING call_id",(manifest.conversation_id,manifest.trace_id,manifest.recording_id,agent,cid,claim))).fetchone()
                if not row: raise ValueError('claim_lost')
                await conn.execute('INSERT INTO anita_rooms.recording_jobs(recording_id,call_id,object_key) VALUES(%s,%s,%s)',(manifest.recording_id,cid,manifest.object_key))

    async def end(self,cid,owner=None,*,cancel=False):
        async with self.pool.connection() as conn:
            async with conn.transaction():
                row=await (await conn.execute("UPDATE anita_rooms.web_calls SET updated_at=CASE WHEN state IN ('closing','closed','failed','abandoned') THEN updated_at ELSE now() END,state=CASE WHEN state IN ('closed','failed','abandoned') THEN state ELSE 'closing' END,tombstone=tombstone OR %s WHERE call_id=%s AND (%s::text IS NULL OR owner=%s) RETURNING call_id",(cancel,cid,owner,owner))).fetchone()
                if row and cancel: await conn.execute("UPDATE anita_rooms.recording_jobs SET cancelled=true,delivery='cancelled',lease_token=NULL,lease_until=NULL WHERE call_id=%s",(cid,))
                return bool(row)

    async def recording(self,cid,*,fence=None,**values):
        allowed={'egress_id','start_intent','capture','delivery','cause','terminal_status','expected_size','ended_at'}
        if not values or set(values)-allowed: raise ValueError('recording_fields_invalid')
        async with self.pool.connection() as conn:
            guards=" AND delivery NOT IN ('verified','cancelled','missing_trace')"
            if values.get('capture') in ('active','ending'):guards+=" AND capture NOT IN ('finalized','partial','failed','missing')"
            if values.get('capture')=='active':guards+=' AND terminal_status IS NULL'
            params=(*values.values(),cid)
            if fence:guards+=' AND lease_token=%s AND lease_until>now()';params+= (fence,)
            return bool(await (await conn.execute('UPDATE anita_rooms.recording_jobs SET '+','.join(k+'=%s' for k in values)+',updated_at=now() WHERE call_id=%s AND NOT cancelled'+guards+' RETURNING recording_id',params)).fetchone())

    async def retry(self,cid,rid):
        """Explicit operator retry; normal stale writes cannot reopen terminals."""
        async with self.pool.connection() as conn:
            return bool(await (await conn.execute("""UPDATE anita_rooms.recording_jobs j SET delivery='waiting_capture',cause='none'
                FROM anita_rooms.web_calls c WHERE j.call_id=c.call_id AND c.call_id=%s AND j.recording_id=%s
                AND NOT c.tombstone AND NOT j.cancelled AND j.delivery<>'verified'
                AND (j.lease_until IS NULL OR j.lease_until<now()) RETURNING j.recording_id""",(cid,rid))).fetchone())

    async def adopt_egress(self,cid,eid):
        async with self.pool.connection() as conn:
            await conn.execute('UPDATE anita_rooms.recording_jobs SET egress_id=%s WHERE call_id=%s AND start_intent AND (egress_id IS NULL OR egress_id=%s)',(eid,cid,eid))

    async def lease(self,cid,seconds=150):
        token=str(uuid4())
        async with self.pool.connection() as conn:
            row=await (await conn.execute("UPDATE anita_rooms.recording_jobs SET lease_token=%s,lease_until=now()+(%s * interval '1 second') WHERE call_id=%s AND NOT cancelled AND (lease_until IS NULL OR lease_until<now()) RETURNING recording_id",(token,seconds,cid))).fetchone()
            return token if row else None

    async def release(self,cid,token):
        async with self.pool.connection() as conn:
            await conn.execute('UPDATE anita_rooms.recording_jobs SET lease_token=NULL,lease_until=NULL WHERE call_id=%s AND lease_token=%s',(cid,token))

    async def event(self,event_id,cid,kind,egress_id=None,status=None,size=None):
        async with self.pool.connection() as conn:
            await conn.execute('INSERT INTO anita_rooms.livekit_events(event_id,call_id,kind,egress_id,status,size) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(event_id,cid,kind,egress_id,status,size))

    async def terminal_event(self,event_id,cid,kind,eid,status,size,ended_at):
        """Terminal allowlist and durable task are committed before webhook 2xx."""
        async with self.pool.connection() as conn:
            async with conn.transaction():
                row=await (await conn.execute('SELECT egress_id FROM anita_rooms.recording_jobs WHERE call_id=%s FOR UPDATE',(cid,))).fetchone()
                if not row or row['egress_id']!=eid:raise ValueError('event_identity_mismatch')
                await conn.execute('INSERT INTO anita_rooms.livekit_events(event_id,call_id,kind,egress_id,status,size) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(event_id,cid,kind,eid,status,size))
                await conn.execute("UPDATE anita_rooms.recording_jobs SET terminal_status=coalesce(terminal_status,%s),expected_size=coalesce(expected_size,%s),ended_at=coalesce(ended_at,%s),capture=CASE WHEN capture IN ('starting','active') THEN 'ending' ELSE capture END WHERE call_id=%s",(status,size,ended_at,cid))
                await conn.execute("UPDATE anita_rooms.web_calls SET state='closing',updated_at=now() WHERE call_id=%s AND state IN ('preparing','active')",(cid,))
