"""Isolated fault-injection control worker; no production configuration mutation."""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
from dotenv import load_dotenv
from anita.rooms.config import RoomSettings
from anita.rooms import worker


def main():
    if os.getenv('ANITA_ALLOW_SYNTHETIC_OPENAI')!='true':raise SystemExit('explicit synthetic test authorization required')
    load_dotenv('.env.rooms-test.local',override=True)
    if not os.getenv('HISTORY_TEST_DATABASE_URL'):raise SystemExit('isolated test database required')
    if os.getenv('ANITA_TEST_EGRESS_DESTINATION_FAILURE')=='true':
        original=RoomSettings.load
        RoomSettings.load=classmethod(lambda cls:replace(original(),s3_internal_endpoint='http://127.0.0.1:9'))
    process=worker.Publisher.process
    async def paused(self,cid):
        if Path('livekit-infra/spike/pause-publication').exists():return
        return await process(self,cid)
    worker.Publisher.process=paused
    asyncio.run(worker.run())

if __name__=='__main__':main()
