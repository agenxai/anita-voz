"""Fail-closed native SIP adoption. Only server-owned public API facts authorize.

Room/participant names and caller attributes stay in the private control DB.
They are never returned as diagnostics or used as an account/customer identity.
"""
import asyncio
from dataclasses import dataclass, field
import hashlib
import os
import re
from livekit.protocol import models


class SIPRejected(ValueError):
    pass


@dataclass(frozen=True)
class SIPSettings:
    trunks: frozenset[str] = field(repr=False)
    rules: frozenset[str] = field(repr=False)

    @classmethod
    def load(cls):
        from pathlib import Path
        if os.getenv('ANITA_SIP_DRAIN_FILE') and Path(os.environ['ANITA_SIP_DRAIN_FILE']).exists():
            raise SIPRejected('sip_draining')
        if os.getenv('ANITA_SIP_ENABLED','false').lower()!='true':
            raise SIPRejected('sip_disabled')
        values=[]
        for name,prefix in [('ANITA_SIP_TRUNK_IDS','ST_'),('ANITA_SIP_RULE_IDS','SDR_')]:
            ids=frozenset(x.strip() for x in os.getenv(name,'').split(',') if x.strip())
            if not ids or any(not re.fullmatch(re.escape(prefix)+r'[A-Za-z0-9]{1,100}',x) for x in ids):
                raise SIPRejected('sip_allowlist_missing')
            values.append(ids)
        return cls(*values)


@dataclass(frozen=True)
class SIPIdentity:
    room_name: str = field(repr=False)
    participant_identity: str = field(repr=False)
    room_sid: str
    dispatch_id: str
    transport_key: str
    caller_id: str | None = field(default=None,repr=False)


def authenticate(settings,room,participants,dispatches,job):
    """No metadata fallback: SIP kind, official attributes and dispatch must agree."""
    if not room.sid or room.sid!=job.room.sid or room.name!=job.room.name:
        raise SIPRejected('sip_room_mismatch')
    candidates=[p for p in participants if p.kind==models.ParticipantInfo.SIP]
    if len(candidates)!=1:raise SIPRejected('sip_participant_ambiguous')
    p=candidates[0];attrs=p.attributes
    trunk=attrs.get('sip.trunkID','');rule=attrs.get('sip.ruleID','');call=attrs.get('sip.callID','')
    if trunk not in settings.trunks or rule not in settings.rules or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',call):
        raise SIPRejected('sip_transport_unauthorized')
    if not p.identity or not p.sid or attrs.get('sip.callStatus') not in ('ringing','active'):
        raise SIPRejected('sip_participant_absent')
    matching=[d for d in dispatches if d.id==job.dispatch_id and d.room==room.name and d.agent_name=='anita-voz']
    # API results, not user supplied job.metadata, bind this job to its native room.
    if len(matching)!=1:raise SIPRejected('sip_dispatch_mismatch')
    key=hashlib.sha256(('sip\0'+trunk+'\0'+rule+'\0'+call).encode()).hexdigest()
    from anita.phone import normalize_phone
    return SIPIdentity(room.name,p.identity,room.sid,job.dispatch_id,key,normalize_phone(attrs.get('sip.phoneNumber')))


async def identify(ctx,transport,settings):
    # Native dispatch can precede participant visibility. Bound that race without
    # opening Realtime/history, accepting arbitrary metadata or connecting audio.
    for attempt in range(20):
        rooms=await transport.rooms(ctx.job.room.name)
        if len(rooms)!=1:raise SIPRejected('sip_room_absent')
        participants=await transport.participants({'room_name':rooms[0].name})
        candidates=[p for p in participants if p.kind==models.ParticipantInfo.SIP]
        if candidates:
            try:
                return authenticate(settings,rooms[0],participants,
                    await transport.dispatches({'room_name':rooms[0].name}),ctx.job)
            except SIPRejected as error:
                # Status attributes can arrive just after the signed join. Only
                # this bounded readiness race is retried; unauthorized IDs/kind
                # or multiple candidates fail immediately.
                if str(error)!='sip_participant_absent' or attempt==19:raise
        elif any(p.kind!=models.ParticipantInfo.AGENT for p in participants):
            raise SIPRejected('sip_participant_ambiguous')
        if attempt<19:await asyncio.sleep(.2)
    raise SIPRejected('sip_participant_absent')


def opaque(value):
    """Opaque technical reference, also safe for strict v2 manifest identity fields."""
    return 'sip-'+hashlib.sha256(value.encode()).hexdigest()
