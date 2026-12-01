"""Contratos propios: ningún objeto SDK, entorno o audio cruza esta frontera."""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from uuid import uuid4, UUID

SCHEMA_VERSION = 1
SECRET_KEY = re.compile(r'(api.?key|authorization|password|secret|token|headers|environment|audio|frames)', re.I)
SECRET_TEXT = re.compile(r'(?:OPENAI_API_KEY|TWENTY_API_KEY|HISTORY_DATABASE_URL|password|api_key)\s*[:=]\s*[^\s,;]+|\b(?:sk-[A-Za-z0-9_-]{8,}|Bearer\s+[^\s]+)|(?:postgres(?:ql)?|https?)://[^\s/@:]+:[^\s/@]+@[^\s]+', re.I)


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def sanitize(value, *, depth=0):
    """JSON de negocio acotado; claves sensibles excluidas y secretos obvios tachados."""
    if depth > 8:
        return {'sanitized': 'depth_limit'}
    if isinstance(value, dict):
        result = {str(k): ('[redacted]' if SECRET_KEY.search(str(k)) else sanitize(v, depth=depth+1)) for k, v in list(value.items())[:200]}
        if len(value)>200:
            result['__history_truncated_keys']=len(value)-200
        return result
    if isinstance(value, (list, tuple)):
        result=[sanitize(v, depth=depth+1) for v in value[:200]]
        if len(value)>200:
            result.append({'__history_truncated_items':len(value)-200})
        return result
    if isinstance(value, str):
        text = SECRET_TEXT.sub('[redacted]', value)
        return text if len(text) <= 32000 else text[:32000] + '[truncated]'
    if isinstance(value, (datetime, UUID)):
        return str(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return '[unsupported]'


def json_value(value):
    if isinstance(value, str):
        try:
            return sanitize(json.loads(value))
        except (ValueError, TypeError):
            return sanitize(value)
    return sanitize(value)


@dataclass(frozen=True)
class HistoryEvent:
    event_id: str
    conversation_id: str
    source_key: str
    received_seq: int
    received_at: str
    kind: str
    payload: dict
    schema_version: int = SCHEMA_VERSION

    @classmethod
    def create(cls, conversation_id, seq, kind, payload, source_key=None):
        clean = sanitize(payload)
        key = source_key or f'{kind}:{seq}'
        return cls(str(uuid4()), conversation_id, key, seq, utcnow(), kind, clean)

    def to_dict(self):
        return asdict(self)


def revision_key(prefix, payload):
    return prefix + ':' + hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def loss_reasons(value):
    """Deliberate content loss is distinct from intentional secret redaction."""
    reasons=set()
    if isinstance(value,str) and value.endswith('[truncated]'):
        reasons.add('text_truncated')
    if isinstance(value,dict):
        if '__history_truncated_keys' in value or '__history_truncated_items' in value:
            reasons.add('collection_truncated')
        if value.get('sanitized')=='depth_limit':
            reasons.add('depth_truncated')
        for child in value.values(): reasons.update(loss_reasons(child))
    elif isinstance(value,list):
        for child in value: reasons.update(loss_reasons(child))
    return reasons
