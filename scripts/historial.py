"""Operación del historial propio; no importa el agente ni llama proveedores."""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from uuid import UUID

from anita.config import get_settings, load_environment
from anita.integrations.history_postgres import HistoryPostgres
from anita.history.models import sanitize
from anita.services.history import recover


def warnings(row, directory):
    result = []
    path = Path(directory) / f"{row['id']}.jsonl"
    if path.exists() and path.stat().st_size:
        result.append('journal_local_pending: la vista PostgreSQL puede estar atrasada')
    if row['lifecycle']=='active':
        result.append('active_or_unconfirmed: no hay cierre reconciliado')
        if (datetime.now(timezone.utc)-row['updated_at']).total_seconds()>45:
            result.append('heartbeat_stale: no demuestra que el propietario haya muerto')
    if row['capture']!='complete':
        result.append('capture_'+row['capture'])
    return result


def observability_reference(row, settings):
    from urllib.parse import urlparse, quote
    reference=row.get('metadata',{}).get('observability',{})
    if not reference: return row
    try:
        parsed=urlparse(getattr(settings,'langfuse_base_url',''))
        if parsed.path not in ('','/') or (parsed.port is not None and not 1<=parsed.port<=65535):return row
    except (ValueError,TypeError):return row
    trace_id=reference.get('trace_id','')
    project=reference.get('project_id','')
    import re
    if (parsed.scheme=='http' and parsed.hostname in ('localhost','127.0.0.1') and
        not parsed.username and not parsed.password and not parsed.query and not parsed.fragment and
        project and project==getattr(settings,'langfuse_project_id','') and re.fullmatch(r'[A-Za-z0-9_-]{1,100}',project) and
        re.fullmatch(r'[0-9a-f]{32}',trace_id)):
        # URL route verified against local Langfuse4.90.0; availability still unverified per session.
        reference['url']=settings.langfuse_base_url.rstrip('/')+'/project/'+quote(project,safe='')+'/traces/'+trace_id
        reference['availability']='verified' if reference.get('ingestion_verified') is True and reference.get('verified_trace_id')==trace_id else 'unverified'
    return row


def markdown(row):
    lines = [f"# Conversación {row['id']}", '', f"Inicio: {row['started_at']}",
             f"Estado: {row['lifecycle']} · Captura: {row['capture']} · Almacenamiento: {row['storage']}", '']
    lines += [f'- Advertencia: {w}' for w in row.get('warnings',[])]
    lines += ['', '## Observabilidad', '', '```json',json.dumps(row.get('metadata',{}).get('observability',{}),ensure_ascii=False,indent=2),'```', '', '## Diálogo', '']
    for turn in row['turns']:
        p=turn['data']
        lines += [f"**{p.get('role')}** (item {turn['source_item_id']}; orden de recepción {turn['received_seq']}):", p.get('text',''),
                  f"Interrumpido: {p.get('interrupted','desconocido')}; reproducción: {p.get('playback','no certificada')}", '']
    lines += ['## Herramientas', '']
    for tool in row['tools']:
        lines += [f"### {tool['data'].get('name','tool')} · {tool['tool_call_id']}", '```json',
                  json.dumps(tool['data'],ensure_ascii=False,indent=2,default=str), '```','']
    lines += ['## Cierre', '', '```json',json.dumps(row['final'],ensure_ascii=False,indent=2,default=str),'```']
    return '\n'.join(lines)+'\n'


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('migrar')
    li=sub.add_parser('listar');li.add_argument('--limite',type=int,default=20);li.add_argument('--offset',type=int,default=0)
    sub.add_parser('ultima')
    ver=sub.add_parser('ver');ver.add_argument('id',type=UUID)
    exp=sub.add_parser('exportar');exp.add_argument('id',type=UUID);exp.add_argument('--formato',choices=['json','markdown'],default='markdown');exp.add_argument('--salida',type=Path,required=True)
    sub.add_parser('recuperar')
    purge=sub.add_parser('purgar');purge.add_argument('--antes-de',required=True);purge.add_argument('--confirmar',action='store_true',help='Confirma borrado explícito de sesiones inactivas anteriores a fecha UTC')
    return p


async def run(args):
    load_environment()
    settings=get_settings()
    if not settings.history_database_url:
        raise ValueError('history_database_url_missing')
    repo=HistoryPostgres(settings.history_database_url)
    try:
        await repo.open()
        if args.command=='migrar':
            await repo.migrate();return {'migration':1}
        if args.command=='recuperar':
            return await recover(repo,settings.history_directory)
        if args.command=='purgar':
            if not args.confirmar:
                raise ValueError('purge_requires_confirmar')
            before=datetime.fromisoformat(args.antes_de.replace('Z','+00:00'))
            if before.tzinfo is None or before.utcoffset().total_seconds()!=0:
                raise ValueError('purge_requires_utc')
            # First recover inactive journals, preserving owner locks. Tombstones prevent resurrection.
            await recover(repo,settings.history_directory)
            ids=await repo.purge(before)
            from anita.integrations.history_journal import HistoryJournal,JournalBusy
            for cid in ids:
                try:
                    journal=HistoryJournal(settings.history_directory,cid)
                except JournalBusy:
                    continue
                try:
                    journal.compact()
                finally:
                    journal.close()
            return {'purged':ids,'external_exports_and_backups':'retención independiente; purga PostgreSQL no borra Langfuse'}
        if args.command=='listar':
            if not 1<=args.limite<=100 or args.offset<0:
                raise ValueError('invalid_pagination')
            rows=await repo.list(args.limite,args.offset)
            for row in rows:
                row['warnings']=warnings(row,settings.history_directory)
            return rows
        if args.command=='ultima':
            rows=await repo.list(1)
            if not rows:
                return None
            cid=rows[0]['id']
        else:
            cid=args.id
        row=await repo.get(str(cid))
        if not row:
            raise ValueError('conversation_not_found')
        row['warnings']=warnings(row,settings.history_directory)
        observability_reference(row,settings)
        if args.command=='exportar':
            content=markdown(row) if args.formato=='markdown' else json.dumps(row,ensure_ascii=False,indent=2,default=str)
            # Exclusive create prevents overwriting unrelated files; owner-only data.
            fd=os.open(args.salida,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as stream:
                stream.write(content)
            return {'exported':str(args.salida)}
        return row
    finally:
        await repo.close()


def main():
    args=parser().parse_args()
    try:
        result=asyncio.run(run(args))
        print(json.dumps(result,ensure_ascii=False,indent=2,default=str))
    except Exception as error:
        # No DSN, SQL values or provider exception text in operating logs.
        code=str(error) if isinstance(error,ValueError) and str(error).replace('_','').isalnum() else type(error).__name__
        print(f'history_command_failed: {code}',file=sys.stderr)
        raise SystemExit(1) from None


if __name__=='__main__':
    main()
