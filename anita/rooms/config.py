"""Fail-closed configuration for the optional local room transport."""
from dataclasses import dataclass,field
import os
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class RoomSettings:
    database_url: str = field(repr=False)
    url: str
    key: str = field(repr=False)
    secret: str = field(repr=False)
    control_secret: str = field(repr=False)
    directory: Path
    s3_endpoint: str
    s3_internal_endpoint: str
    s3_key: str = field(repr=False)
    s3_secret: str = field(repr=False)
    bucket: str = 'anita-egress'

    @classmethod
    def load(cls):
        required=['HISTORY_DATABASE_URL','LIVEKIT_URL','LIVEKIT_API_KEY','LIVEKIT_API_SECRET',
                  'ANITA_ROOMS_CONTROL_SECRET','ANITA_ROOMS_S3_KEY','ANITA_ROOMS_S3_SECRET']
        if any(not os.getenv(k) for k in required): raise ValueError('rooms_configuration_missing')
        if len(os.environ['ANITA_ROOMS_CONTROL_SECRET'])<32: raise ValueError('rooms_secret_invalid')
        url=os.environ['LIVEKIT_URL']
        if urlsplit(url).hostname not in ('localhost','127.0.0.1'): raise ValueError('rooms_local_only')
        return cls(os.environ['HISTORY_DATABASE_URL'],url,os.environ['LIVEKIT_API_KEY'],
            os.environ['LIVEKIT_API_SECRET'],os.environ['ANITA_ROOMS_CONTROL_SECRET'],
            Path(os.getenv('ANITA_ROOMS_DIRECTORY','livekit-infra')),
            os.getenv('ANITA_ROOMS_S3_ENDPOINT','http://localhost:9090'),
            os.getenv('ANITA_ROOMS_S3_INTERNAL_ENDPOINT','http://seaweed:8333'),
            os.environ['ANITA_ROOMS_S3_KEY'],os.environ['ANITA_ROOMS_S3_SECRET'])
