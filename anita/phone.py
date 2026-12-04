"""Structural international caller-ID normalization; never infer a country."""
import re


def normalize_phone(value):
    if not isinstance(value,str) or len(value)>64 or not re.fullmatch(r'[+0-9 ()-]+',value):
        return None
    compact=re.sub(r'[ ()-]','',value)
    if compact.startswith('00'): compact='+'+compact[2:]
    return compact if re.fullmatch(r'\+[1-9][0-9]{6,14}',compact) else None
