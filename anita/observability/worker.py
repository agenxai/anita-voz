"""Redactor aislado y terminable: protocolo JSON por stdin/stdout, sin red."""
import json
import sys
from anita.observability.redaction import LocalRedactor


def main():
    raw=sys.stdin.buffer.read(6*1024*1024+1)
    if len(raw)>6*1024*1024: raise ValueError('projection_limit')
    snapshot=json.loads(raw)
    r=LocalRedactor()
    for payload in snapshot:
        r.learn(payload,kind='TITLE' if 'opportunity' in payload.get('tool','') else 'FINCA' if 'company' in payload.get('tool','') else 'PERSONA')
    print(json.dumps({'values':[r.value(p) for p in snapshot],'omitted':r.omitted},ensure_ascii=False))


if __name__=='__main__': main()
