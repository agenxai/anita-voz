"""Typed LiveKit effects; never persist raw responses, requests or signed URLs."""
from datetime import timedelta
import json
import aiohttp
from livekit import api
from livekit.protocol import egress,models


class Transport:
    def __init__(self,settings):
        self.settings=settings
        self.client=api.LiveKitAPI(settings.url,settings.key,settings.secret,
            timeout=aiohttp.ClientTimeout(total=10),failover=False)

    async def close(self): await self.client.aclose()

    def token(self,row):
        if row.get('origin','web')!='web':raise ValueError('sip_token_forbidden')
        return api.AccessToken(self.settings.key,self.settings.secret).with_identity(row['participant_identity']).with_ttl(timedelta(seconds=60)).with_grants(api.VideoGrants(
            room_join=True,room=row['room_name'],room_create=False,room_admin=False,room_record=False,
            can_publish=True,can_publish_sources=['microphone'],can_subscribe=True,can_publish_data=False,
            can_update_own_metadata=False,can_manage_agent_session=False)).to_jwt()

    async def rooms(self,name): return (await self.client.room.list_rooms(api.ListRoomsRequest(names=[name]))).rooms
    async def create(self,row):
        return await self.client.room.create_room(api.CreateRoomRequest(name=row['room_name'],
            empty_timeout=60,departure_timeout=30,max_participants=4,metadata=json.dumps({'call_id':str(row['call_id'])})))
    async def dispatches(self,row): return await self.client.agent_dispatch.list_dispatch(row['room_name'])
    async def dispatch(self,row):
        return await self.client.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
            room=row['room_name'],agent_name='anita-voz',metadata=json.dumps({'call_id':str(row['call_id'])})))
    async def participants(self,row):
        return (await self.client.room.list_participants(api.ListParticipantsRequest(room=row['room_name']))).participants
    async def delete(self,row): await self.client.room.delete_room(api.DeleteRoomRequest(room=row['room_name']))
    async def egresses(self,row):
        return (await self.client.egress.list_egress(egress.ListEgressRequest(room_name=row['room_name']))).items
    async def stop(self,eid): return await self.client.egress.stop_egress(egress.StopEgressRequest(egress_id=eid))

    def matches(self,info,row):
        request=info.egress
        return (info.room_name==row['room_name'] and request.HasField('media') and
            not request.media.audio.capture_all and
            [(r.participant_identity,r.channel) for r in request.media.audio.routes]==[
                (row['participant_identity'],egress.AUDIO_CHANNEL_LEFT),
                (row['agent_identity'],egress.AUDIO_CHANNEL_RIGHT)] and
            len(request.outputs)==1 and request.outputs[0].file.filepath==row['object_key'])

    async def start(self,row):
        s=self.settings
        request=egress.StartEgressRequest(room_name=row['room_name'],
            media=egress.MediaSource(audio=egress.AudioConfig(capture_all=False,routes=[
                egress.AudioRoute(participant_identity=row['participant_identity'],channel=egress.AUDIO_CHANNEL_LEFT),
                egress.AudioRoute(participant_identity=row['agent_identity'],channel=egress.AUDIO_CHANNEL_RIGHT)])),
            advanced=egress.EncodingOptions(audio_codec=models.OPUS,audio_frequency=48000,audio_bitrate=64),
            outputs=[egress.Output(file=egress.FileOutput(file_type=egress.OGG,filepath=row['object_key'],disable_manifest=True))],
            storage=egress.StorageConfig(s3=egress.S3Upload(access_key=s.s3_key,secret=s.s3_secret,
                endpoint=s.s3_internal_endpoint,region='us-east-1',bucket=s.bucket,force_path_style=True)))
        return await self.client.egress.start_egress(request)
