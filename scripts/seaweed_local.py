"""Create separate private SeaweedFS credentials/configuration; never replace MinIO."""
import argparse
import json
import os
from pathlib import Path
import secrets
from dotenv import dotenv_values
from anita.recordings.store import atomic_json, private_directory

ROOT=Path(__file__).resolve().parents[1]


def initialize(root):
    root=private_directory(root)
    config=root/'s3.json'
    env=root/'seaweed.env'
    if config.exists() or env.exists():
        if not config.is_file() or not env.is_file() or any(p.is_symlink() or p.stat().st_mode&0o077 for p in (config,env)):
            raise ValueError('existing_credentials_invalid')
        return False
    key='anita-'+secrets.token_hex(8)
    secret=secrets.token_hex(32)
    atomic_json(config,{'identities':[{'name':'anita-langfuse','credentials':[{'accessKey':key,'secretKey':secret}],
        'actions':['Admin:langfuse','Read:langfuse','Write:langfuse','List:langfuse','Tagging:langfuse']} ]})
    fd=os.open(env,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as file:
        file.write(f'LF_SEAWEED_ACCESS_KEY={key}\nLF_SEAWEED_SECRET_KEY={secret}\n')
        file.flush();os.fsync(file.fileno())
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,default=ROOT/'recordings-infra')
    parser.add_argument('--prepare-migration',action='store_true')
    parser.add_argument('--initialize-bucket',action='store_true')
    parser.add_argument('--endpoint',default='http://localhost:9090')
    parser.add_argument('--origin',default='http://localhost:3000')
    parser.add_argument('--langfuse-env',type=Path,default=ROOT/'.env.langfuse.local')
    args=parser.parse_args()
    os.umask(0o077)
    try:
        created=initialize(args.directory)
        values=dotenv_values(args.directory/'seaweed.env')
        if args.prepare_migration:
            if args.langfuse_env.is_symlink() or args.langfuse_env.stat().st_mode&0o077:
                raise ValueError('credentials_not_private')
            source=dotenv_values(args.langfuse_env)
            connections={
                'migration-source.env':{'S3_ENDPOINT':'http://localhost:19001','S3_ACCESS_KEY':'langfuse','S3_SECRET_KEY':source['LF_MINIO_PASSWORD']},
                'migration-destination.env':{'S3_ENDPOINT':args.endpoint,'S3_ACCESS_KEY':values['LF_SEAWEED_ACCESS_KEY'],'S3_SECRET_KEY':values['LF_SEAWEED_SECRET_KEY']},
            }
            for name,data in connections.items():
                path=args.directory/name
                if path.exists():
                    if path.is_symlink() or path.stat().st_mode&0o077 or dict(dotenv_values(path))!=data:
                        raise ValueError('existing_migration_configuration_differs')
                else:
                    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                    with os.fdopen(fd,'w') as file:
                        file.writelines(key+'='+value+'\n' for key,value in data.items())
                        file.flush();os.fsync(file.fileno())
        if args.initialize_bucket:
            from anita.integrations.s3_archive import client,ensure_bucket
            ensure_bucket(client(args.endpoint,values['LF_SEAWEED_ACCESS_KEY'],values['LF_SEAWEED_SECRET_KEY']),'langfuse',args.origin)
        print('Configuración Seaweed privada creada.' if created else 'Configuración existente conservada.')
    except (OSError,ValueError): parser.exit(1,'Configuración privada inválida; no se regeneraron claves.\n')

if __name__=='__main__': main()
