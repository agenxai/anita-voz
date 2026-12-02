"""Conservative durable reservation before room/dispatch/history/Realtime effects."""
from anita.config import get_settings
from anita.recordings.store import Store
import os


async def admit(control,cid,settings):
    base=get_settings();maximum=int(os.getenv('ANITA_ROOMS_SPOOL_BYTES',str(base.recording_spool_bytes)));margin=base.recording_min_free_bytes
    # Both roots share this quota, including leftovers and pending captures.
    spool=Store(base.recording_directory).check_capacity(maximum,margin)
    backup=Store(settings.directory/'backup').check_capacity(maximum,margin)
    available=max(0,spool+backup-maximum)
    if not await control.reserve(cid,available,5*100*1024**2):raise ValueError('spool_capacity')
