"""Reconcile external effects from durable intentions, never blind retry a start."""
from datetime import datetime,timezone
import asyncio
import os
import socket
import psycopg
from psycopg.rows import dict_row
from contextlib import asynccontextmanager
from livekit.protocol import egress

TERMINAL={egress.EGRESS_COMPLETE,egress.EGRESS_FAILED,egress.EGRESS_ABORTED,egress.EGRESS_LIMIT_REACHED}


class RoomService:
    def __init__(self,control,transport):
        self.control=control;self.transport=transport;self._effects=asyncio.Semaphore(4)

    @asynccontextmanager
    async def effect_lock(self,cid):
        # A dedicated PG advisory lock serializes effects across backend/worker processes.
        # Crash releases the lock; persisted intent prevents repeating an uncertain effect.
        # Advisory locks use separate bounded connections: holding a pool slot while
        # nested repository calls borrow another can deadlock all four pool slots.
        async with self._effects, await psycopg.AsyncConnection.connect(self.control.pool.conninfo,
                autocommit=True,connect_timeout=2,options='-c statement_timeout=2000',row_factory=dict_row) as conn:
            row=await (await conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,42)) AS acquired',(str(cid),))).fetchone()
            if not row['acquired']:yield False;return
            try:yield True
            finally: await conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,42))',(str(cid),))

    async def reconcile(self,cid):
        async with self.effect_lock(cid) as acquired:
            if acquired:await self._reconcile(cid)

    async def _reconcile(self,cid):
        c=self.control;t=self.transport;row=await c.get(str(cid))
        if row is None:return
        if row['state']=='preparing' and not row.get('reservation_bytes',0):
            if (datetime.now(timezone.utc)-row['created_at']).total_seconds()>45:
                await c.patch(cid,state='failed',cause='admission_missing')
            return
        if row['conversation_id'] and row['state'] in ('preparing','active'):
            async with c.pool.connection() as conn:
                history=await (await conn.execute('SELECT owner,lifecycle FROM conversations WHERE id=%s',(row['conversation_id'],))).fetchone()
            # RTC can retain a crashed participant until its transport timeout.
            # A locally verified missing PID closes only this owned call sooner.
            if history and history['lifecycle']=='active':
                owner=history['owner']
                if owner.get('host')==socket.gethostname() and isinstance(owner.get('pid'),int):
                    try:os.kill(owner['pid'],0)
                    except ProcessLookupError:
                        await c.end(cid);await c.patch(cid,cause='agent_job_dead');row=await c.get(str(cid))
                    except PermissionError:pass
        rooms=await t.rooms(row['room_name'])
        if row['room_sid'] and not rooms and row['state'] in ('preparing','active'):
            # Once assigned, an absent room is a terminal transport fact. Do not
            # call ListParticipants (404) forever or recreate this same identity.
            # The closing branch still reconciles its own Egress independently.
            await c.end(cid);await c.patch(cid,cause='room_missing');row=await c.get(str(cid))
        if row['state'] in ('closed','failed','abandoned','closing') or row['tombstone']:
            if rooms: await t.delete(row)
            if not row['egress_id'] and row['start_intent']:
                infos=[x for x in await t.egresses(row) if t.matches(x,row)]
                for candidate in infos:
                    if candidate.status not in TERMINAL:await t.stop(candidate.egress_id)
                if len(infos)==1:
                    await c.adopt_egress(cid,infos[0].egress_id)
                    row=await c.get(str(cid))
                    await self.observe(row,infos[0])
            if row['egress_id']:
                infos=await t.egresses(row)
                info=next((x for x in infos if x.egress_id==row['egress_id']),None)
                if info and info.status not in TERMINAL: await t.stop(info.egress_id)
                if info: await self.observe(row,info)
            if row['recording_id'] and not row['start_intent'] and not row['egress_id']:
                # Keep the durable publication task pending until its manifest
                # has also been finalized; the worker then releases admission.
                await c.recording(cid,capture='missing',cause='capture_not_started')
            if row['state']=='closing': await c.patch(cid,state='closed')
            return
        if row.get('origin')=='sip' and (not row['room_sid'] or not row['dispatch_id']):
            await c.end(cid);await c.patch(cid,cause='sip_adoption_incomplete');return
        if not row['room_sid']:
            if len(rooms)>1: await c.end(cid);await c.patch(cid,cause='ambiguous_room');return
            if not rooms:
                if row['room_intent']:
                    await c.end(cid);await c.patch(cid,cause='room_start_unknown');return
                await c.patch(cid,room_intent=True)
                if (await c.get(str(cid)))['state']!='preparing':return
                room=await t.create(row)
            else: room=rooms[0]
            # Ownership metadata must match even when adopting a previous timed-out request.
            import json
            try: own=json.loads(room.metadata).get('call_id')==str(cid)
            except (ValueError,TypeError):own=False
            if not own: await c.end(cid);await c.patch(cid,cause='room_identity_mismatch');return
            await c.patch(cid,room_sid=room.sid);row=await c.get(str(cid))
        if not row['dispatch_id']:
            dispatches=await t.dispatches(row)
            own=[d for d in dispatches if d.agent_name=='anita-voz' and d.metadata=='{"call_id": "'+str(cid)+'"}']
            if len(own)>1: await c.end(cid);await c.patch(cid,cause='ambiguous_dispatch');return
            if not own:
                if row['dispatch_intent']:
                    await c.end(cid);await c.patch(cid,cause='dispatch_start_unknown');return
                await c.patch(cid,dispatch_intent=True)
                if (await c.get(str(cid)))['state']!='preparing':return
                dispatch=await t.dispatch(row)
            else:dispatch=own[0]
            await c.patch(cid,dispatch_id=dispatch.id);row=await c.get(str(cid))
        participants=await t.participants(row)
        present=any(p.identity==row['participant_identity'] for p in participants)
        now=datetime.now(timezone.utc)
        if present: await c.patch(cid,last_present=now)
        if row.get('origin')=='sip' and not present:
            await c.end(cid);await c.patch(cid,cause='sip_participant_missing');return
        agent_present=any(p.identity==row['agent_identity'] for p in participants) if row['agent_identity'] else False
        if agent_present:await c.patch(cid,agent_last_present=now)
        if row['agent_identity'] and not agent_present and (now-row.get('agent_last_present',row['created_at'])).total_seconds()>45:
            await c.end(cid);await c.patch(cid,cause='agent_absent');return
        if row['state']=='preparing' and (now-row['created_at']).total_seconds()>65:
            await c.end(cid);await c.patch(cid,cause='preparation_timeout');return
        if (now-row['created_at']).total_seconds()>min(1800,(100*1024*1024-44)/64000) or (now-row['last_present']).total_seconds()>45:
            await c.end(cid);await c.patch(cid,cause='transport_timeout');return
        if row['recording_id'] and not row['egress_id']:
            infos=[x for x in await t.egresses(row) if t.matches(x,row)]
            if len(infos)>1: await c.end(cid);await c.recording(cid,capture='unknown',cause='ambiguous_egress');return
            if not infos:
                if row['start_intent']:
                    await c.end(cid);await c.recording(cid,capture='unknown',cause='egress_start_unknown');return
                if not present or not any(p.identity==row['agent_identity'] for p in participants):return
                if not await c.recording(cid,start_intent=True):return
                row=await c.get(str(cid))
                if row['state'] in ('closing','closed','failed','abandoned') or row['tombstone']:return
                info=await t.start(row)
            else:info=infos[0]
            await c.adopt_egress(cid,info.egress_id)
            await self.observe(row,info)
        elif row['egress_id']:
            infos=await t.egresses(row)
            info=next((x for x in infos if x.egress_id==row['egress_id']),None)
            if info:await self.observe(row,info)

    async def observe(self,row,info):
        c=self.control;cid=str(row['call_id'])
        if info.room_name!=row['room_name']:raise ValueError('egress_room_mismatch')
        if row.get('egress_id') and row['egress_id']!=info.egress_id:raise ValueError('egress_identity_mismatch')
        if info.status==egress.EGRESS_ACTIVE:
            await c.recording(cid,capture='active')
        elif info.status in TERMINAL:
            files=[f for f in info.file_results if f.filename==row['object_key'] or f.filename.endswith('/'+row['object_key'])]
            # Filename alone is never used as a path; only the stored expected key is read.
            await c.terminal_event('poll-'+info.egress_id+'-'+str(info.status),cid,'egress_ended',info.egress_id,
                info.status,files[0].size if len(files)==1 else None,info.ended_at)
