"""Copy and verify S3 objects in maintenance. Credentials come only from private env files.

Use inverted source/destination for rollback after destination has received new writes.
No endpoints in Langfuse are changed by this command. No object or volume is deleted.
"""
import argparse
import json
import os
from pathlib import Path
from dotenv import dotenv_values
from anita.integrations.s3_archive import client,copy_verified,inventory
from anita.recordings.store import atomic_json,private_directory


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['inventario','copiar'])
    parser.add_argument('--source-env',type=Path,required=True)
    parser.add_argument('--destination-env',type=Path)
    parser.add_argument('--bucket',default='langfuse')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--writers-stopped',action='store_true',help='Operator confirms all writers are stopped and queues preserved/drained')
    parser.add_argument('--preserve-destination-extras',action='store_true',help='Rollback only: retain extra destination keys, explicitly report a superset')
    args=parser.parse_args()
    os.umask(0o077)
    def connect(path):
        if path.is_symlink() or path.stat().st_mode&0o077: raise ValueError('credentials_not_private')
        values=dotenv_values(path)
        return client(values['S3_ENDPOINT'],values['S3_ACCESS_KEY'],values['S3_SECRET_KEY'])
    try:
        folder=private_directory(args.output.parent)
        source=connect(args.source_env)
        if args.command=='copiar':
            if not args.writers_stopped or not args.destination_env: raise ValueError('maintenance_required')
            baseline,after=copy_verified(source,connect(args.destination_env),args.bucket,temporary_directory=folder,
                require_exact=not args.preserve_destination_extras)
            result={'source':baseline,'destination':after,'verified':True,'source_preserved':True,
                'destination_extras':len(set(after)-set(baseline)),'exact_inventory':after==baseline}
        else: result={'inventory':inventory(source,args.bucket)}
        atomic_json(args.output,result)
        print(json.dumps({'verified':result.get('verified',False),'objects':len(result.get('source',result.get('inventory',{}))),'source_preserved':True}))
    except Exception:
        parser.exit(1,'Migración/inventario no verificados. No se cambiaron endpoints ni se borró el origen.\n')

if __name__=='__main__': main()
