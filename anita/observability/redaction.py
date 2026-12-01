"""Redacción local por conversación; errores nunca devuelven contenido original."""
import re
from anita.history.models import SECRET_TEXT
from uuid import UUID

OMITTED = '[CONTENIDO OMITIDO]'
MARKER = r'\[(?:(?:PERSONA|FINCA|LUGAR)_[1-9][0-9]*|CONTACTO|UBICACIÓN|SECRETO|CONTENIDO OMITIDO)\]'
COORDINATES = re.compile(r'[-+]?\d{1,3}\.\d{4,}\s*[,;]\s*[-+]?\d{1,3}\.\d{4,}')
CONTACT = re.compile(r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|(?:\+?\d[\d ().-]{6,}\d)|https?://\S+|\b(?:sk-|Bearer\s+)\S+', re.I)
DICTATED = re.compile(r'\b(?:(?:cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince|veinte|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien|ciento|doscientos|trescientos|cuatrocientos|quinientos|seiscientos|setecientos|ochocientos|novecientos)\s*[,.-]?\s*(?:y\s+)?){4,}', re.I)
INTRO_PERSON = re.compile(r'(?i)\b(?:le habla|me llamo|mi nombre es|soy(?: el productor| la productora)?)\s+([a-záéíóúñü][a-záéíóúñü ]{1,70}?)(?=\s+y\b|\s+(?:de|desde)\b|[,.;!?]|$)')
INTRO_FARM = re.compile(r'(?i)\b(?:finca(?: se llama)?|empresa(?: se llama)?)\s+([a-záéíóúñü][a-záéíóúñü ]{1,80}?)(?=\s+y\b|[,.;!?]|$)')
SENSITIVE = re.compile(r'email|correo|phone|tel[eé]fono|address|direcci[oó]n|document|identific|website|web|password|secret|token|authorization|header|dsn|api.?key', re.I)
SENSITIVE_FIELDS={'email','correo','phone','telefono','telefonos','emails','phones','address','direccion','dirección','document','documento','website','web','sitio_web','password','secret','token','authorization','headers','api_key','dsn','history_database_url','openai_api_key','twenty_api_key'}
IDENTITY = re.compile(r'^(?:name|first_name|last_name|nombres?|apellidos?|company_name)$', re.I)

KEYS={'text','name','title','first_name','last_name','nombre','nombres','apellidos','company_name','arguments','result','registro','detalle','coincidencias','limite','necesidad','requirement','amount','monto','currency','moneda','amountMicros','currencyCode','nested','note','phases','occurred_at','started_speaking_at','stopped_speaking_at'}
TECHNICAL_FIELDS={'role','tool','status','business_outcome','source','time_source','playback',
    'currency','moneda','currencyCode','amount','monto','amountMicros','revision','item_id','tool_call_id','type','tipo','estado','stage','etapa','started_at','ended_at',
    'occurred_at','started_speaking_at','stopped_speaking_at','is_final','interrupted'}
OPENINGS={'Necesito','Tengo','Gracias','Quiero','Hola','Buenas','Buen','Mi','Me','Soy',
    'El','La','Le','Por','Para','Una','Un','No','Sí','Si','En','Con','Y','Qué','Cómo',
    'Registre','Actualización','Twenty','Prefiero','Recibimos','Cotizar','Solicito','Cuántas','Puede','Claro','Entiendo','Vamos','También','Entonces','Anita','Grupo','BIOS','Esta','Es','Buenos','Días','Qué'}


class LocalRedactor:
    def __init__(self, nlp=None):
        if nlp is None:
            import spacy
            nlp = spacy.load('es_core_news_sm', disable=['parser','lemmatizer','attribute_ruler'])
        self.nlp = nlp
        self.entities = {}
        self.counts = {}
        self.omitted = 0

    def alias(self, text, kind='PERSONA'):
        key = str(text).strip()
        if not key:
            return key
        if key.casefold() not in self.entities:
            # Repeated first name or surname keeps the already learned person's alias.
            for original, existing in self.entities.values():
                if kind in ('PERSONA','LUGAR') and existing.startswith('[PERSONA_') and re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',original,re.I):
                    self.entities[key.casefold()]=(key,existing)
                    return existing
            self.counts[kind] = self.counts.get(kind, 0) + 1
            self.entities[key.casefold()] = (key, f'[{kind}_{self.counts[kind]}]')
        return self.entities[key.casefold()][1]

    def learn(self, value, *, kind='PERSONA', depth=0, assistant=False):
        if depth > 8:
            return
        if isinstance(value, dict):
            if 'opportunity' in str(value.get('tool','')): kind='TITLE'
            first=value.get('first_name') or value.get('nombres')
            last=value.get('last_name') or value.get('apellidos')
            if isinstance(first,str) and isinstance(last,str) and first and last:
                self.alias(first+' '+last,'PERSONA')
            for key, child in list(value.items())[:100]:
                if key in TECHNICAL_FIELDS or str(key).endswith('_id') or key=='id':
                    continue
                if IDENTITY.match(str(key)) and isinstance(child,str) and not (kind=='TITLE' and key in ('name','nombre')):
                    self.alias(child,'PERSONA' if key not in ('name','nombre','company_name') else kind)
                else:
                    self.learn(child,kind=kind,depth=depth+1,assistant=value.get('role')=='assistant' if isinstance(value,dict) else assistant)
        elif isinstance(value,(tuple,list)):
            for child in value[:100]: self.learn(child,kind=kind,depth=depth+1,assistant=value.get('role')=='assistant' if isinstance(value,dict) else assistant)
        elif isinstance(value,str) and len(value)<=32000:
            if not assistant:
                for match in INTRO_PERSON.finditer(value):
                    if match.group(1).casefold()=='anita' and re.search(r'\b(?:asistente virtual|asistente de Grupo BIOS)\b',value,re.I): continue
                    self.alias(match.group(1),'PERSONA')
            for match in INTRO_FARM.finditer(value): self.alias(match.group(1),'FINCA')
            for match in re.finditer(r'(?i)\bdesde\s+([a-záéíóúñü]+(?:\s+[a-záéíóúñü]+){0,2})(?=[,.;!?]|$)',value):
                if match.group(1).split()[0].casefold() not in {'ayer','hoy','mañana','hace','entonces','que'}:
                    self.alias(match.group(1),'LUGAR')
            for entity in self.nlp(value).ents:
                if entity.label_ in ('PER','LOC','ORG') and entity.text not in OPENINGS and entity.text not in {'Grupo BIOS','Grupo Bios','Hola Anita','Gracias Anita','Buenas Anita'}:
                    self.alias(entity.text,'PERSONA' if entity.label_=='PER' else 'FINCA' if entity.label_=='ORG' else 'LUGAR')

    def text(self, value):
        if not isinstance(value,str) or len(value)>32000:
            self.omitted += 1
            return OMITTED
        try:
            # Learn the entire snapshot first, so late identity also masks earlier text.
            value = SECRET_TEXT.sub('[SECRETO]',value)
            value = re.sub(r'(?i)(?:password|secret|token|authorization|api[_ -]?key)\s*[:=]\s*\S+', '[SECRETO]',value)
            value = COORDINATES.sub('[UBICACIÓN]',value)
            value = CONTACT.sub('[CONTACTO]',value)
            value = re.sub(r'(?i)\b[\w.+-]+\s+arroba\s+[\w -]+(?:\s+punto\s+[\w-]+)+', '[CONTACTO]',value)
            value = re.sub(r'(?i)\b(?:direcci[oó]n|c[eé]dula|documento|vereda|calle|carrera)\s+(?:es\s+)?[^,;.!?]+', lambda m:self._omit_segment(),value)
            value = DICTATED.sub('[CONTACTO]',value)
            value = re.sub(r'(?i)\b((?:mi|el)\s+(?:correo|celular|tel[eé]fono|n[uú]mero)\s+(?:es|:)\s+)([^.;!?]+?)(?=\s+(?:y\s+(?:mi|el|quiero|necesito|prefiero)|pero|por ahora)\b|[.;!?]|$)', lambda m:m.group(1)+(m.group(2) if re.fullmatch(MARKER,m.group(2).strip()) else self._omit_segment()),value)
            if self.entities:
                pattern=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(x[0]) for x in sorted(self.entities.values(),key=lambda pair:len(pair[0]),reverse=True))+r')(?!\w)',re.I)
                # One pass over original text; aliases are opaque and never reprocessed.
                parts=re.split('('+MARKER+')',value)
                value=''.join(part if re.fullmatch(MARKER,part) else pattern.sub(lambda m:self.entities[m.group(0).casefold()][1],part) for part in parts)
            # Only unresolved bracket segments are uncertain; sentence capitals
            # and contact channel words do not make an entire message private.
            parts=re.split('('+MARKER+')',value)
            value=''.join(part if re.fullmatch(MARKER,part) else re.sub(r'\[[^]]+\]',lambda m:self._omit_segment(),part) for part in parts)
            return value
        except Exception:
            self.omitted += 1
            return OMITTED

    def _omit_segment(self):
        self.omitted += 1
        return OMITTED

    def withhold(self):
        self.omitted += 1
        return OMITTED

    def value(self, value, depth=0, title=False):
        if depth>8: return self.withhold()
        if isinstance(value,dict):
            title=title or 'opportunity' in str(value.get('tool',''))
            result={}
            self.omitted += max(0,len(value)-100)
            for key,child in list(value.items())[:100]:
                if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',str(key)):
                    self.omitted += 1;continue
                if key not in KEYS and key not in TECHNICAL_FIELDS and not IDENTITY.match(str(key)) and not SENSITIVE.search(str(key)) and key not in ('id','company_id','person_id','opportunity_id','empresa_id','persona_id','oportunidad_id'):
                    self.omitted += 1;continue
                if key in ('occurred_at','started_at','ended_at','started_speaking_at','stopped_speaking_at'):
                    result[key]=child if child is None or isinstance(child,(int,float)) else self.withhold()
                elif key in ('role','tool','source','time_source','playback','type','tipo','estado','revision','stage','etapa','status','business_outcome'):
                    allowed={'role':{'user','assistant'},'tool':{'search_companies','search_people','create_company','create_person','create_opportunity','update_company','update_person','update_opportunity','unknown'},
                        'source':{'conversation_item_added','user_input_transcribed'},'time_source':{'sdk_event','sdk_speech','sdk_item'},
                        'playback':{'uncertain','not_applicable'},'type':{'person','company','opportunity'},'tipo':{'person','company','opportunity'},
                        'estado':{'creado','actualizado','existente','sin_cambios'},'stage':{'NEW','CONTACTED','PROPOSAL_SENT','NEGOTIATION','WON','LOST'},
                        'status':{'running','done','error','cancelled','incomplete'},'business_outcome':{'observed_result','unknown','rejected'}}
                    allowed['etapa']=allowed['stage']
                    valid=isinstance(child,str) and (child in allowed.get(key,set()) or (key=='revision' and re.fullmatch(r'[a-f0-9]{16}',child)))
                    result[key]=child if valid else self.withhold()
                elif SENSITIVE.search(str(key)):
                    if str(key).casefold() in SENSITIVE_FIELDS: result[key]=child if child is None or child=='' else '[SECRETO]' if re.search(r'password|secret|token|authorization|header|dsn|api.?key',str(key),re.I) else '[CONTACTO]'
                    else: self.omitted += 1
                elif key in ('amount','monto','amountMicros','currency','moneda','currencyCode') and (child is None or isinstance(child,(int,float)) or isinstance(child,str) and re.fullmatch(r'[0-9.,+-]*|[A-Z]{3}',child)):
                    result[key]=child
                elif IDENTITY.match(str(key)) and title and key in ('name','nombre'):
                    result[key]=self.text(child) if isinstance(child,str) else child if child is None else self.withhold()
                elif IDENTITY.match(str(key)):
                    result[key]=child if child is None or child=='' else self.entities[str(child).casefold()][1] if str(child).casefold() in self.entities else self.withhold()
                elif key in ('item_id','tool_call_id') and isinstance(child,str) and re.fullmatch(r'(?:item|call|msg|fnc|hist)[A-Za-z0-9_-]{1,120}',child):
                    result[key]=child
                elif str(key).endswith('_id') or key=='id':
                    if child is None or child=='':
                        result[key]=child;continue
                    try: result[key]=str(UUID(str(child)))
                    except (ValueError,TypeError): result[key]=self.withhold()
                else: result[key]=self.value(child,depth+1,title)
            return result
        if isinstance(value,(list,tuple)):
            self.omitted += max(0,len(value)-100)
            return [self.value(x,depth+1,title) for x in value[:100]]
        if isinstance(value,str): return self.text(value)
        if value is None or isinstance(value,(int,float,bool)): return value
        return self.withhold()
